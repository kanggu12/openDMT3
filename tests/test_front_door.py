"""The front door, ./dmt3: its arguments and the commands it builds from them. Nothing here runs Docker: every
command is looked at as the list it would run."""

import contextlib
import glob
import importlib.machinery
import importlib.util
import io
import os
import re
import shutil
import signal
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.ports import not_a_web_server

# The repository's top folder (this file is in tests/).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    """dmt3 as a module: it is a program without the .py ending, so it is loaded from its path."""
    loader = importlib.machinery.SourceFileLoader("dmt3_front_door", os.path.join(ROOT, "dmt3"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


dmt3 = load()
# Every docker compose command starts with this.
COMPOSE = ["docker", "compose", "-f", os.path.join(ROOT, "compose.yaml")]


def args_of(*argv):
    """The parsed arguments of ./dmt3 argv."""
    return dmt3.parser().parse_args(list(argv))


class LoadedAsModuleTest(unittest.TestCase):
    def test_loading_it_keeps_the_test_process_s_pipe_handling(self):
        # Run as the program, dmt3 lets a closed pipe end it quietly (`| head`); loaded here as a module it must not
        # change that for the whole test process, where a write to a closed socket has to stay an error (a test that
        # stops a server's thread ended the unit tests with SIGPIPE, exit 243).
        import signal
        load()
        self.assertEqual(signal.getsignal(signal.SIGPIPE), signal.SIG_IGN)

    def test_run_as_the_program_it_starts_where_the_platform_has_no_such_signal(self):
        # Windows' Python has no SIGPIPE: the front door starts there all the same (it stopped with an
        # AttributeError before it read its command line).
        import subprocess
        import sys
        code = ("import runpy, signal, sys\n"
                "del signal.SIGPIPE\n"
                "sys.argv = ['dmt3']\n"
                "runpy.run_path(%r, run_name='__main__')\n" % os.path.join(ROOT, "dmt3"))
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        self.assertIn("usage: ./dmt3 <command>", done.stdout)


class HealthCheckTest(unittest.TestCase):
    """./dmt3 check's look at /health: every way it fails is one line with its fix, never a traceback."""

    def test_a_program_that_answers_but_not_as_a_web_server_is_named_with_the_flag_that_moves_the_part(self):
        for what, flag in (("the site", "--web"), ("the admin pages", "--admin")):
            with self.subTest(what=what), not_a_web_server() as port:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    # Before, http.client's BadStatusLine (not an OSError) went up as a traceback.
                    self.assertFalse(dmt3.check_health("127.0.0.1", port, what))
                said = out.getvalue()
                self.assertIn("answers, but not as a web server (BadStatusLine): another program holds port %d" % port,
                              said)
                self.assertIn("move %s with ./dmt3 ports %s PORT" % (what, flag), said)


class ArgumentsTest(unittest.TestCase):
    def test_alone_it_lists_every_command(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(dmt3.main([]), 0)
        for name, _ in dmt3.COMMANDS:
            self.assertRegex(out.getvalue(), r"\n  %s +\S" % re.escape(name))

    def test_help_lists_the_commands_in_the_same_order(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            dmt3.main(["--help"])
        # Each command starts its own line, indented by four spaces.
        positions = [out.getvalue().index("\n    %s" % n) for n, _ in dmt3.COMMANDS]
        self.assertEqual(positions, sorted(positions))

    def test_the_commands_are_the_ones_the_guides_name(self):
        self.assertEqual([n for n, _ in dmt3.COMMANDS],
                         ["setup", "catalog", "image", "up", "down", "restart", "status", "logs", "backup", "backups",
                          "restore", "copy-database", "database-state", "trust", "trust-add", "trust-remove",
                          "sign-in", "add-player", "check", "invite", "ports", "layout", "cache", "expose", "doctor",
                          "repair", "remove", "build", "test"])

    def test_restore_needs_a_name_and_an_unknown_command_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                args_of("restore")
            with self.assertRaises(SystemExit):
                args_of("deploy")

    def test_defaults(self):
        self.assertEqual(args_of("setup").admin, "BOSS")
        self.assertEqual(args_of("logs").tail, 200)
        self.assertEqual(args_of("build").out, os.path.join(ROOT, "build", "windows"))


class CommandsTest(unittest.TestCase):
    def test_up_down_restart_status_and_logs(self):
        # The image is got before (cmd_up): Compose then neither builds nor pulls.
        self.assertEqual(dmt3.simple_command(args_of("up"), False),
                         COMPOSE + ["up", "-d", "--no-build", "--pull", "never"])
        self.assertEqual(dmt3.simple_command(args_of("down"), False), COMPOSE + ["down"])
        self.assertEqual(dmt3.simple_command(args_of("restart"), False), COMPOSE + ["restart", "server"])
        self.assertEqual(dmt3.simple_command(args_of("status"), False), COMPOSE + ["ps", "server"])
        self.assertEqual(dmt3.simple_command(args_of("logs", "-f", "-n", "50"), False),
                         COMPOSE + ["logs", "--tail", "50", "-f", "server"])

    def test_the_database_commands_use_the_servers_own_command_line(self):
        # In the running container with exec (which skips the image's entry point, so --data is given) ...
        self.assertEqual(dmt3.simple_command(args_of("backup"), True),
                         COMPOSE + ["exec", "-T", "server", "python", "-m", "opendmt3.server", "--data", "/data",
                                    "--backup"])
        # ... or in a new container that goes away, which gets --data from the entry point.
        self.assertEqual(dmt3.simple_command(args_of("backups"), False),
                         COMPOSE + ["run", "--rm", "-T", "server", "--backups"])
        self.assertEqual(dmt3.simple_command(args_of("restore", "openDMT3-20261101-120000-manual.sqlite"), False),
                         COMPOSE + ["run", "--rm", "-T", "server", "--restore",
                                    "openDMT3-20261101-120000-manual.sqlite"])

    def test_copy_database_and_database_state_are_the_servers_own_with_the_password_by_name(self):
        # SWITCH-08
        with mock.patch.dict(os.environ, {"OPENDMT3_DB_PASSWORD": "Pw-Made-Up-3"}):
            command = dmt3.simple_command(args_of("copy-database", "postgresql://u@db/n", "--replace"), True)
        self.assertEqual(command, COMPOSE + ["exec", "-T", "-e", "OPENDMT3_DB_PASSWORD", "server", "python", "-m",
                                             "opendmt3.server", "--data", "/data", "--copy-database",
                                             "postgresql://u@db/n", "--replace"])
        # The password by its name alone: never its value on a command line.
        self.assertNotIn("Pw-Made-Up-3", " ".join(command))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENDMT3_DB_PASSWORD", None)
            self.assertEqual(dmt3.simple_command(args_of("copy-database", "mysql://u@db/n"), False),
                             COMPOSE + ["run", "--rm", "-T", "server", "--copy-database", "mysql://u@db/n"])
        self.assertEqual(dmt3.simple_command(args_of("database-state"), False),
                         COMPOSE + ["run", "--rm", "-T", "server", "--database-state"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            args_of("copy-database")

    def test_the_trusted_authorities_are_the_servers_own_the_file_read_from_standard_input(self):
        # TRUST-09
        self.assertEqual(dmt3.simple_command(args_of("trust"), False),
                         COMPOSE + ["run", "--rm", "-T", "server", "--trust"])
        self.assertEqual(dmt3.simple_command(args_of("trust-remove", "ab12" * 4), True)[-2:],
                         ["--trust-remove", "ab12" * 4])
        # The file is on this PC and the server in its container: handed in on standard input.
        self.assertEqual(dmt3.trust_add_command(True)[-2:], ["--trust-add", "-"])
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(dmt3.cmd_trust_add(args_of("trust-add", "/no/such/file.pem")), 2)
        self.assertIn("refused: /no/such/file.pem cannot be read", said.getvalue())

    def test_sign_in_is_the_servers_own_its_files_read_here_and_handed_in(self):
        # SIGN-56
        self.assertEqual(dmt3.sign_in_command(["providers"], False),
                         (COMPOSE + ["run", "--rm", "-T", "server", "sign-in", "providers"], None))
        self.assertEqual(dmt3.sign_in_command(["--json", "show", "corp-ad"], True)[0],
                         COMPOSE + ["exec", "-T", "server", "python", "-m", "opendmt3.server", "--data", "/data",
                                    "sign-in", "--json", "show", "corp-ad"])
        # A client certificate's and its key's files are on this PC, the server in its container: both read here and
        # handed in on standard input (@-), the other words as given.
        where = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, where)
        for name, text in (("c.pem", "-----BEGIN CERTIFICATE-----\nMADEUP\n-----END CERTIFICATE-----\n"),
                           ("k.pem", "-----BEGIN PRIVATE KEY-----\nMADEUP\n-----END PRIVATE KEY-----\n")):
            with open(os.path.join(where, name), "w", encoding="utf-8") as f:
                f.write(text)
        command, stdin = dmt3.sign_in_command(["set", "corp-ad", "tls_cert=@" + os.path.join(where, "c.pem"),
                                               "tls_key=@" + os.path.join(where, "k.pem"), "tls=verify"], True)
        self.assertEqual(command[-6:], ["sign-in", "set", "corp-ad", "tls_cert=@-", "tls_key=@-", "tls=verify"])
        self.assertIn("BEGIN CERTIFICATE", stdin)
        self.assertIn("BEGIN PRIVATE KEY", stdin)
        # The key never on a command line.
        self.assertNotIn("MADEUP", " ".join(command))
        with mock.patch.object(dmt3, "is_running", return_value=False), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(dmt3.main(["sign-in", "set", "corp-ad", "tls_key=@/no/such/client.key"]), 2)
        self.assertIn("refused: /no/such/client.key cannot be read", said.getvalue())

    def test_add_player_passes_only_what_was_given(self):
        self.assertEqual(dmt3.simple_command(args_of("add-player", "nova"), False),
                         COMPOSE + ["run", "--rm", "-T", "server", "--add-player", "nova"])
        self.assertEqual(dmt3.simple_command(args_of("add-player", "NOVA", "--password", "pass1234", "--dj", "DJ NOVA",
                                                     "--admin"), True)[-7:],
                         ["--add-player", "NOVA", "--password", "pass1234", "--dj", "DJ NOVA", "--admin"])

    def test_build_runs_the_windows_build_into_the_folder_given(self):
        self.assertEqual(dmt3.simple_command(args_of("build", "/tmp/out"), False),
                         [os.path.join(ROOT, "packaging", "windows", "build.sh"), "/tmp/out"])

    def test_the_commands_that_do_more_build_no_single_command(self):
        for name in ("setup", "catalog", "check", "doctor", "test"):
            with self.subTest(name=name):
                self.assertIsNone(dmt3.simple_command(args_of(name), False))

    def test_backup_asks_whether_the_server_runs_and_runs_one_command(self):
        with mock.patch.object(dmt3, "is_running", return_value=True), \
                mock.patch.object(dmt3, "run", return_value=(0, "")) as ran:
            self.assertEqual(dmt3.main(["backup"]), 0)
        ran.assert_called_once()
        self.assertIn("exec", ran.call_args[0][0])

    def test_test_runs_the_unit_tests_the_boundary_test_and_pyflakes(self):
        names = [n for n, _ in dmt3.test_commands("/usr/bin/python3")]
        self.assertEqual(names, ["unit tests", "the boundary test", "pyflakes"])
        commands = dict(dmt3.test_commands("/usr/bin/python3"))
        # The unit tests on several processes at once (tests/parallel.py), as CI runs them; one with --one-process, N
        # with --jobs.
        self.assertEqual(commands["unit tests"], ["/usr/bin/python3", "-m", "tests.parallel"])
        self.assertEqual(dict(dmt3.test_commands("/usr/bin/python3", one_process=True))["unit tests"][-1],
                         "--one-process")
        self.assertEqual(dict(dmt3.test_commands("/usr/bin/python3", jobs=3))["unit tests"][-2:], ["--jobs", "3"])
        # pyflakes on the same Python as the tests (--python's, where a virtual environment has it), never on the one
        # that runs ./dmt3, which may have no pip to put it in (PEP 668).
        self.assertEqual(dict(dmt3.test_commands("/opt/venv/bin/python"))["pyflakes"][:3],
                         ["/opt/venv/bin/python", "-m", "pyflakes"])
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            self.assertIn("run: python -m tests.parallel", f.read())
        # The package, the tests, the front door, and the scripts that build and release it (the wizard among them).
        self.assertEqual(commands["pyflakes"][-5:], ["opendmt3", "tests", "dmt3", "packaging", ".github"])
        self.assertTrue(dmt3.WIZARD.startswith("packaging"))


class ImageTest(unittest.TestCase):
    """./dmt3 image: the published image of this version unless --build, built when it cannot be pulled."""

    def setUp(self):
        # Nothing here runs Docker or writes .env: every command and every write is recorded instead.
        self.ran, self.env, self.here = [], {}, set()
        patches = [mock.patch.object(dmt3, "run", side_effect=self.fake_run),
                   mock.patch.object(dmt3, "write_env", side_effect=self.env.update),
                   mock.patch.object(dmt3, "read_env", side_effect=lambda: {k: v for k, v in self.env.items() if v}),
                   mock.patch.object(dmt3, "has_image", side_effect=lambda name: name in self.here),
                   mock.patch.object(dmt3, "say"), mock.patch.dict(os.environ, {}, clear=False)]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        # The variable from the test's own environment would choose for it.
        os.environ.pop(dmt3.IMAGE_ENV, None)
        self.pull_works = True

    def fake_run(self, cmd, capture=False):
        self.ran.append(cmd)
        if cmd[:2] == ["docker", "pull"]:
            return (0 if self.pull_works else 1), ""
        return 0, ""

    def test_the_published_image_is_pulled_when_it_is_not_here(self):
        self.assertEqual(dmt3.cmd_image(args_of("image")), 0)
        self.assertEqual(self.ran, [["docker", "pull", dmt3.published_image()]])
        # Nothing is kept: .env names no image, so the next version's is the next one pulled.
        self.assertNotIn(dmt3.IMAGE, self.env.values())

    def test_an_image_already_here_is_neither_pulled_nor_built(self):
        self.here.add(dmt3.published_image())
        self.assertEqual(dmt3.cmd_image(args_of("image")), 0)
        # Only asked which version it is (an older release's is never run), never pulled or built.
        self.assertFalse([cmd for cmd in self.ran if cmd[:2] == ["docker", "pull"] or "build" in cmd], self.ran)

    def test_no_published_image_builds_this_clone_and_keeps_it(self):
        self.pull_works = False
        self.assertEqual(dmt3.cmd_image(args_of("image")), 0)
        # With the recipe, which names the build this clone's own.
        self.assertEqual(self.ran[-1], COMPOSE + ["-f", dmt3.BUILD_FILE, "build", "server"])
        self.assertEqual(self.env[dmt3.IMAGE_ENV], dmt3.IMAGE)

    def test_build_builds_and_published_goes_back(self):
        dmt3.cmd_image(args_of("image", "--build"))
        self.assertEqual(self.ran, [COMPOSE + ["-f", dmt3.BUILD_FILE, "build", "server"]])
        self.assertEqual(dmt3.chosen_image(), dmt3.IMAGE)
        self.ran.clear()
        dmt3.cmd_image(args_of("image", "--published"))
        self.assertEqual(self.ran, [["docker", "pull", dmt3.published_image()]])
        self.assertEqual(dmt3.chosen_image(), dmt3.published_image())

    def test_published_asked_for_by_name_is_never_built_instead(self):
        self.pull_works = False
        self.assertEqual(dmt3.cmd_image(args_of("image", "--published")), 1)
        self.assertNotIn(COMPOSE + ["-f", dmt3.BUILD_FILE, "build", "server"], self.ran)

    def test_the_setup_gets_the_image_with_this_same_file(self):
        step = dmt3.setup_plan(args_of("setup", "--build"), accounts=1)[0]
        self.assertEqual(step[0], "image")
        self.assertEqual(step[2][1:], [os.path.join(ROOT, "dmt3"), "image", "--build"])


class ExposeTest(unittest.TestCase):
    """./dmt3 expose: the Caddyfile and .env, and every Compose command reading edge.yaml while the site is exposed."""

    def setUp(self):
        # .env and the Caddyfile's folder are the test's own; nothing runs Docker.
        self.env, self.ran = {}, []
        self.edge = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.edge)
        # The images Docker has here: Caddy's, as on a server PC that ran it before, unless a test takes it away.
        self.here = {dmt3.image_in(dmt3.EDGE_FILE)}
        # Whether a docker pull works (no network: it does not).
        self.pull_works = True
        patches = [mock.patch.object(dmt3, "write_env", side_effect=self.write),
                   mock.patch.object(dmt3, "read_env", side_effect=lambda: dict(self.env)),
                   mock.patch.object(dmt3, "EDGE_DIR", self.edge),
                   mock.patch.object(dmt3, "is_running", return_value=True),
                   mock.patch.object(dmt3, "run", side_effect=self.fake_run),
                   mock.patch.object(dmt3, "has_image", side_effect=lambda name: name in self.here),
                   mock.patch.object(dmt3, "say"), mock.patch.object(dmt3, "problem")]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def write(self, values):
        for name, value in values.items():
            if value is None:
                self.env.pop(name, None)
            else:
                self.env[name] = value

    def fake_run(self, cmd, capture=False):
        # Every command recorded; a pull answers as the network lets it.
        self.ran.append(cmd)
        if cmd[:2] == ["docker", "pull"]:
            return (0 if self.pull_works else 1), ""
        return 0, ""

    def test_caddys_image_is_the_one_edge_yaml_names_and_the_docs_say(self):
        image = dmt3.image_in(dmt3.EDGE_FILE)
        self.assertRegex(image, r"^caddy:\d+\.\d+\.\d+-alpine$")
        # The closed network's guide has its owner save and load this same release.
        with open(os.path.join(ROOT, "docs", "closed-network.md"), encoding="utf-8") as f:
            named = set(re.findall(r"caddy:[\w.-]+", f.read()))
        self.assertEqual(named, {image})

    def test_a_server_pc_that_never_ran_caddy_pulls_its_image_before_compose_starts_it(self):
        # A fresh server PC (and CI's runner): Compose here never pulls, so ./dmt3 gets Caddy's image itself.
        self.here.clear()
        self.assertEqual(dmt3.cmd_expose(args_of("expose", "dmt3.example.org")), 0)
        edge_compose = ["docker", "compose", "-f", dmt3.COMPOSE_FILE, "-f", dmt3.EDGE_FILE]
        self.assertEqual(self.ran, [["docker", "pull", dmt3.image_in(dmt3.EDGE_FILE)],
                                    edge_compose + ["up", "-d", "--no-build", "--pull", "never"],
                                    edge_compose + ["restart", "edge"]])

    def test_caddys_image_that_cannot_be_pulled_stops_before_compose_and_says_how_to_load_it(self):
        self.here.clear()
        self.pull_works = False
        self.assertEqual(dmt3.cmd_expose(args_of("expose", "dmt3.lan", "--local-ca")), 1)
        # Nothing started: Compose would refuse at once without the image.
        self.assertEqual(self.ran, [["docker", "pull", dmt3.image_in(dmt3.EDGE_FILE)]])
        self.assertIn("docker load -i caddy.tar", dmt3.problem.call_args[0][1])

    def test_up_while_exposed_gets_caddys_image_after_the_servers(self):
        self.env.update(EDGE_NAME="dmt3.example.org", SITE_ADDRESS="https://dmt3.example.org/")
        self.here.clear()
        with mock.patch.object(dmt3, "settle_admin_port"), \
                mock.patch.object(dmt3, "refuse_old_image", return_value=0), \
                mock.patch.object(dmt3, "site_lines", return_value=""):
            self.assertEqual(dmt3.cmd_up(args_of("up", "--no-build")), 0)
        self.assertEqual(self.ran[0], ["docker", "pull", dmt3.image_in(dmt3.EDGE_FILE)])
        self.assertEqual(self.ran[1][-5:], ["up", "-d", "--no-build", "--pull", "never"])

    def test_up_with_the_site_not_exposed_never_asks_for_caddy(self):
        self.here.clear()
        with mock.patch.object(dmt3, "settle_admin_port"), \
                mock.patch.object(dmt3, "refuse_old_image", return_value=0), \
                mock.patch.object(dmt3, "site_lines", return_value=""):
            self.assertEqual(dmt3.cmd_up(args_of("up", "--no-build")), 0)
        self.assertFalse([cmd for cmd in self.ran if cmd[:2] == ["docker", "pull"]], self.ran)

    def test_expose_writes_the_caddyfile_and_starts_caddy_beside_the_server(self):
        self.assertEqual(dmt3.cmd_expose(args_of("expose", "dmt3.example.org", "--email", "me@example.org")), 0)
        with open(os.path.join(self.edge, "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        # Caddy shares the server's network: the site at 127.0.0.1:4730.
        self.assertIn("dmt3.example.org {\n    reverse_proxy 127.0.0.1:4730", caddy)
        self.assertEqual(self.env, {"EDGE_NAME": "dmt3.example.org", "SITE_ADDRESS": "https://dmt3.example.org/"})
        edge_compose = ["docker", "compose", "-f", dmt3.COMPOSE_FILE, "-f", dmt3.EDGE_FILE]
        # The server again with edge.yaml, then Caddy started again to read its new Caddyfile.
        self.assertEqual(self.ran, [edge_compose + ["up", "-d", "--no-build", "--pull", "never"],
                                    edge_compose + ["restart", "edge"]])

    def test_off_goes_back_to_compose_yaml_alone_and_caddy_goes(self):
        self.env.update(EDGE_NAME="dmt3.example.org", SITE_ADDRESS="https://dmt3.example.org/")
        self.assertEqual(dmt3.cmd_expose(args_of("expose", "--off")), 0)
        self.assertEqual(self.env, {})
        # Caddy by its name, with the files that name it; then the server's own files alone, nothing else of the
        # project's taken (REPO-138).
        self.assertEqual(self.ran, [["docker", "compose", "-f", dmt3.COMPOSE_FILE, "-f", dmt3.EDGE_FILE, "rm", "--stop",
                                     "--force", "edge"],
                                    COMPOSE + ["up", "-d", "--no-build", "--pull", "never"]])

    def test_a_private_authority_brings_its_root(self):
        root = os.path.join(self.edge, "given-root.pem")
        with open(root, "w") as f:
            f.write("-----BEGIN CERTIFICATE-----\n")
        dmt3.cmd_expose(args_of("expose", "dmt3.lan", "--ca", "https://ca.lan/acme/directory", "--ca-root", root))
        with open(os.path.join(self.edge, "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        self.assertIn("acme_ca https://ca.lan/acme/directory", caddy)
        # Where edge.yaml mounts .edge/ in Caddy's container.
        self.assertIn("acme_ca_root /etc/caddy/ca-root.pem", caddy)
        self.assertTrue(os.path.isfile(os.path.join(self.edge, "ca-root.pem")))

    def test_the_sites_own_certificate_is_copied_where_caddy_reads_it(self):
        # EXPOSE-04
        from tests.server import tls_fixtures as fx
        if not fx.HAVE:
            self.skipTest("needs the cryptography package")
        made = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, made)
        ca = fx.authority(made)
        site = fx.signed(made, ca, common="dmt3.lan", names=("dmt3.lan",), name="site")
        self.assertEqual(dmt3.cmd_expose(args_of("expose", "dmt3.lan", "--cert", site.cert_file, "--key",
                                                 site.key_file)), 0)
        said = " ".join(str(c.args[0]) for c in dmt3.say.call_args_list)
        with open(os.path.join(self.edge, "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        # Where edge.yaml mounts .edge/ in Caddy's container.
        self.assertIn("    tls /etc/caddy/site.crt /etc/caddy/site.key", caddy)
        with open(os.path.join(self.edge, "site.crt"), encoding="ascii") as f:
            self.assertEqual(f.read(), site.cert_pem)
        if os.name != "nt":
            self.assertEqual(os.stat(os.path.join(self.edge, "site.key")).st_mode & 0o777, 0o600)
        self.assertIn("The site's certificate: dmt3.lan, valid until ", said)
        # Without its key: refused before anything is written.
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            dmt3.cmd_expose(args_of("expose", "dmt3.lan", "--cert", site.cert_file))

    def test_an_address_needs_the_local_authority(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            dmt3.cmd_expose(args_of("expose", "192.168.0.5"))
        dmt3.cmd_expose(args_of("expose", "192.168.0.5", "--local-ca"))
        self.assertEqual(self.env["SITE_ADDRESS"], "https://192.168.0.5/")

    def test_edge_yaml_puts_caddy_in_the_servers_network(self):
        with open(dmt3.EDGE_FILE, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('network_mode: "service:server"', text)
        self.assertIn('command: ["--web-host", "127.0.0.1", "--proxy", "127.0.0.1"]', text)
        # The site's own port is not published beside Caddy's.
        self.assertIn("ports: !override", text)
        self.assertNotIn("4730:4730", text)
        self.assertIn("- ./.edge:/etc/caddy:ro", text)


class EnvFileTest(unittest.TestCase):
    """.env saved by Notepad (a byte-order mark, CRLF, spaces around = ) reads as the same variables."""

    def test_a_notepad_env_reads_the_same_and_is_tidied(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder)
        path = os.path.join(folder, ".env")
        with open(path, "wb") as f:
            f.write("\ufeffGAME_DIR = '/srv/game'\r\n# a note\r\nSITE_ADDRESS= http://192.168.0.5:4730/ \r\n".encode())
        with mock.patch.object(dmt3, "ENV_FILE", path):
            self.assertEqual(dmt3.read_env(), {"GAME_DIR": "/srv/game", "SITE_ADDRESS": "http://192.168.0.5:4730/"})
            dmt3.tidy_env()
            with open(path, "rb") as f:
                self.assertEqual(f.read(), b"GAME_DIR='/srv/game'\n# a note\nSITE_ADDRESS=http://192.168.0.5:4730/\n")
            # Written again, the variables stay and nothing else moves.
            dmt3.write_env({"EDGE_NAME": "dmt3.example.org"})
            self.assertEqual(dmt3.read_env()["GAME_DIR"], "/srv/game")
            self.assertEqual(dmt3.read_env()["EDGE_NAME"], "dmt3.example.org")

    @unittest.skipIf(os.name == "nt", "a file's rights are not Windows' own")
    def test_an_env_kept_to_its_owner_stays_so(self):
        # REPO-120: a password by hand in .env, the file its owner's alone; tidied, then written: the same rights, where
        # every other user of the PC could read it after either before.
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder)
        path = os.path.join(folder, ".env")
        with open(path, "w", encoding="utf-8") as f:
            f.write("OPENDMT3_DB_PASSWORD=made-up \n")
        os.chmod(path, 0o600)
        with mock.patch.object(dmt3, "ENV_FILE", path):
            for change in (dmt3.tidy_env, lambda: dmt3.write_env({"SITE_ADDRESS": "http://192.168.0.5:4730/"})):
                change()
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
                self.assertEqual(os.listdir(folder), [".env"])
            self.assertEqual(dmt3.read_env()["OPENDMT3_DB_PASSWORD"], "made-up")


class PortsTest(unittest.TestCase):
    """./dmt3 ports: kept in .env, read by every command; two parts never on one port."""

    def setUp(self):
        self.env, self.ran = {}, []
        patches = [mock.patch.object(dmt3, "write_env", side_effect=lambda v: [self.env.pop(k, None) if x is None else
                                                                             self.env.__setitem__(k, x)
                                                                             for k, x in v.items()]),
                   mock.patch.object(dmt3, "read_env", side_effect=lambda: dict(self.env)),
                   mock.patch.object(dmt3, "is_running", return_value=True),
                   mock.patch.object(dmt3, "run", side_effect=lambda cmd, capture=False: self.ran.append(cmd) or (0, "")),
                   mock.patch.object(dmt3, "say")]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_new_ports_are_kept_and_the_server_starts_again_on_them(self):
        self.assertEqual(dmt3.cmd_ports(args_of("ports", "--game", "5725", "--web", "8080")), 0)
        self.assertEqual(self.env, {"GAME_PORT": "5725", "WEB_PORT": "8080"})
        self.assertEqual((dmt3.game_port(), dmt3.web_port()), (5725, 8080))
        self.assertEqual(self.ran, [COMPOSE + ["up", "-d", "--no-build", "--pull", "never"]])
        # The usual one again: nothing kept for it.
        dmt3.cmd_ports(args_of("ports", "--web", "4730"))
        self.assertEqual(self.env, {"GAME_PORT": "5725"})

    def test_one_port_for_two_parts_is_refused_and_undone(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            dmt3.cmd_ports(args_of("ports", "--game", "4730"))
        self.assertEqual(self.env, {})

    def test_remove_keeps_the_data_unless_asked_and_asked_again(self):
        # .env and the Caddyfile that a removal with the data deletes are the test's own (none), never the clone's.
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder)
        with mock.patch.object(dmt3, "has_image", return_value=False), \
                mock.patch.object(dmt3, "ENV_FILE", os.path.join(folder, ".env")), \
                mock.patch.object(dmt3, "EDGE_DIR", folder), mock.patch.dict(os.environ, {}, clear=False):
            # The project as compose.yaml names it, whatever the environment running the tests says.
            os.environ.pop("COMPOSE_PROJECT_NAME", None)
            self.assertEqual(dmt3.cmd_remove(args_of("remove")), 0)
            self.assertEqual(self.ran[0], COMPOSE + ["down", "--remove-orphans"])
            self.assertFalse([cmd for cmd in self.ran if cmd[:3] == ["docker", "volume", "rm"]])
            self.ran.clear()
            # --delete-data with no --yes and no terminal to ask at: nothing goes.
            with mock.patch.object(dmt3, "ask", return_value=False):
                self.assertEqual(dmt3.cmd_remove(args_of("remove", "--delete-data")), 1)
            self.assertEqual(self.ran, [])
            # With --yes: a backup read out first, then the volume with the rest.
            with mock.patch.object(dmt3, "last_backup_out", return_value="/clone/opendmt3-backup.sqlite") as backup:
                self.assertEqual(dmt3.cmd_remove(args_of("remove", "--delete-data", "--yes")), 0)
            backup.assert_called_once()
            # Then what Docker still has of the project is looked at: by its label, and by the volumes' names.
            self.assertEqual(self.ran, [COMPOSE + ["down", "--remove-orphans", "-v"]] +
                             2 * [["docker", "volume", "ls", "-q", "--filter",
                                   "label=com.docker.compose.project=opendmt3"], ["docker", "volume", "ls", "-q"]])


class SetupTest(unittest.TestCase):
    def setUp(self):
        # No installer from an earlier build may join the steps by itself.
        patcher = mock.patch.object(dmt3, "default_installer", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_first_run_makes_the_image_the_folder_the_owner_and_starts(self):
        steps = dmt3.setup_steps(args_of("setup"), accounts=0)
        what = [w for w, _ in steps]
        self.assertEqual(what, ["the server image", "the data folder", "the first account, BOSS, with the admin pages",
                                "the server"])
        self.assertEqual(steps[2][1], COMPOSE + ["run", "--rm", "-T", "server", "--add-player", "BOSS", "--admin"])
        self.assertEqual(steps[-1][1], COMPOSE + ["up", "-d", "server"])

    def test_a_second_run_makes_no_account(self):
        what = [w for w, _ in dmt3.setup_steps(args_of("setup"), accounts=2)]
        self.assertFalse(any("account" in w for w in what))

    def test_the_song_list_and_the_installer_are_mounted_read_only(self):
        with tempfile.TemporaryDirectory() as game:
            installer = os.path.join(game, "setup.exe")
            steps = dict(dmt3.setup_steps(args_of("setup", "--game", game, "--installer", installer, "--no-start"),
                                          accounts=1))
        songs = steps["the song list from %s" % game]
        # The game folder read-only at its own path, read as root (a folder only its owner reads), no other service.
        self.assertIn("%s:%s:ro" % (game, game), songs)
        self.assertEqual(songs[songs.index("--user") + 1], "root")
        self.assertIn("--no-deps", songs)
        self.assertEqual(songs[-3:], ["--catalog", game, "--setup-only"])
        copy = steps["the installer for the Download page"]
        self.assertIn("%s:/in/openDMT3-win-Setup.exe:ro" % installer, copy)
        self.assertEqual(copy[-2:], ["/in/openDMT3-win-Setup.exe", "/data/downloads/openDMT3-win-Setup.exe"])
        # --no-start: nothing is started.
        self.assertNotIn("the server", steps)


class ReleasePackageTest(unittest.TestCase):
    def test_the_build_s_installer_is_found_under_the_release_s_name(self):
        with tempfile.TemporaryDirectory() as built:
            releases = os.path.join(built, "releases")
            os.makedirs(releases)
            with mock.patch.object(dmt3, "BUILD_DIR", built):
                # No build yet: no installer to hand out.
                self.assertIsNone(dmt3.default_installer())
                # Builds' installers in the folder: the newer version's (by its name, these hold no version).
                for version in ("0.4.2", "0.4.10", "0.4.3"):
                    name = "opendmt3-launcher-%s-windows-x64-installer.exe" % version
                    with open(os.path.join(releases, name), "wb") as f:
                        f.write(b"MZ")
                self.assertEqual(os.path.basename(dmt3.default_installer()),
                                 "opendmt3-launcher-0.4.10-windows-x64-installer.exe")
                # A build of a release from before 0.4.2 named it -setup.exe: still an installer, older here.
                with open(os.path.join(releases, "opendmt3-launcher-0.4.1-windows-x64-setup.exe"), "wb") as f:
                    f.write(b"MZ")
                self.assertEqual(os.path.basename(dmt3.default_installer()),
                                 "opendmt3-launcher-0.4.10-windows-x64-installer.exe")

    def test_the_clone_s_own_commands_say_so_in_a_folder_of_the_server_alone(self):
        # A folder of the server's files alone (the Linux and macOS zip of the releases up to 0.4.1) has no tests/ and
        # no packaging/windows/: ./dmt3 test and build say where they run.
        with tempfile.TemporaryDirectory() as package, mock.patch.object(dmt3, "ROOT", package), \
                mock.patch.dict(os.environ):
            # The package's own code is there (its version names the image ./dmt3 runs); the image is not chosen yet,
            # as in CI, where no ./dmt3 before this one set it.
            os.environ.pop(dmt3.IMAGE_ENV, None)
            os.makedirs(os.path.join(package, "opendmt3"))
            with open(os.path.join(package, "opendmt3", "__init__.py"), "w", encoding="utf-8") as f:
                f.write('__version__ = "0.0.0"\n')
            for command in ("test", "build"):
                with self.subTest(command=command), contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(dmt3.main([command]), 2)
                self.assertIn("runs in a clone of the repository", out.getvalue())


class SetupOptionsTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(dmt3, "default_installer", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_steps_have_keys_and_a_password_given_goes_to_the_account(self):
        plan = dmt3.setup_plan(args_of("setup", "--admin", "NOVA", "--password", "pass1234"), accounts=0)
        self.assertEqual([key for key, _, _ in plan], ["image", "data", "account", "server"])
        self.assertEqual(plan[2][2][-5:], ["--add-player", "NOVA", "--admin", "--password", "pass1234"])
        # An empty installer is none, even with one from a build.
        with mock.patch.object(dmt3, "default_installer", return_value="/build/setup.exe"):
            self.assertIn("installer", [k for k, _, _ in dmt3.setup_plan(args_of("setup"), accounts=1)])
            none = dmt3.setup_plan(argparse_namespace(installer=""), accounts=1)
        self.assertNotIn("installer", [k for k, _, _ in none])

    def test_only_setup_alone_at_a_terminal_opens_the_wizard(self):
        self.assertTrue(dmt3.asked_nothing(["setup"]))
        self.assertFalse(dmt3.asked_nothing(["setup", "--game", "/g"]))
        self.assertFalse(dmt3.asked_nothing(["up"]))
        with mock.patch.object(dmt3, "wizard") as wizard, mock.patch.object(dmt3, "cmd_setup", return_value=0) as old, \
                mock.patch.object(dmt3.sys.stdin, "isatty", return_value=True), \
                mock.patch.object(dmt3.sys.stdout, "isatty", return_value=True):
            wizard.return_value.run.return_value = 0
            self.assertEqual(dmt3.main(["setup"]), 0)
            wizard.return_value.run.assert_called_once()
            old.assert_not_called()
            # With an option it runs as before, without questions.
            dmt3.main(["setup", "--no-start"])
            old.assert_called_once()
        # From a script (no terminal) too.
        with mock.patch.object(dmt3, "wizard") as wizard, mock.patch.object(dmt3, "cmd_setup", return_value=0) as old, \
                mock.patch.object(dmt3.sys.stdin, "isatty", return_value=False):
            dmt3.main(["setup"])
        wizard.assert_not_called()
        old.assert_called_once()

    def test_catalog_without_a_folder_or_a_kept_one_says_how(self):
        with mock.patch.object(dmt3, "read_env", return_value={}), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            dmt3.main(["catalog"])
        self.assertIn("./dmt3 catalog PATH", err.getvalue())

    def test_catalog_looks_first_and_reads_nothing_from_a_folder_with_no_game(self):
        with tempfile.TemporaryDirectory() as empty, mock.patch.object(dmt3, "run") as ran, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(dmt3.main(["catalog", empty]), 1)
        ran.assert_not_called()
        self.assertIn("FAIL  This is not a folder or an archive holding client data.", out.getvalue())
        self.assertNotIn("Traceback", out.getvalue())


def argparse_namespace(**changes):
    """./dmt3 setup's arguments with some changed (as the wizard gives them)."""
    args = args_of("setup")
    for name, value in changes.items():
        setattr(args, name, value)
    return args


class GameFolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.tmp)
        # A game folder whose archives are links into another folder, as a copy that keeps the big files elsewhere.
        self.game = os.path.join(self.tmp, "game")
        self.store = os.path.join(self.tmp, "store", "pack")
        os.makedirs(os.path.join(self.game, "pack"))
        os.makedirs(self.store)
        for name in ("Big.pak", "Other.pak"):
            open(os.path.join(self.store, name), "w").close()
            os.symlink(os.path.join(self.store, name), os.path.join(self.game, "pack", name))
        # A relative link inside the folder needs nothing more; a dangling one is left out.
        open(os.path.join(self.game, "Client.exe"), "w").close()
        os.symlink("../Client.exe", os.path.join(self.game, "pack", "inside.exe"))
        os.symlink(os.path.join(self.tmp, "gone", "x.pak"), os.path.join(self.game, "pack", "gone.pak"))

    def test_the_folders_links_point_into_are_mounted_too(self):
        mounts, refused = dmt3.game_mounts(self.game)
        self.assertEqual((mounts, refused), ([self.game, self.store], []))
        self.assertEqual(dmt3.mount_args(mounts), ["-v", "%s:%s:ro" % (self.game, self.game),
                                                   "-v", "%s:%s:ro" % (self.store, self.store)])
        command = dmt3.catalog_command(self.game)
        self.assertIn("%s:%s:ro" % (self.store, self.store), command)
        self.assertEqual(dmt3.kept_game(self.game), (self.game, self.store))

    def test_a_system_folder_is_never_mounted(self):
        os.symlink("/etc/hostname", os.path.join(self.game, "pack", "system.pak"))
        mounts, refused = dmt3.game_mounts(self.game)
        self.assertEqual(refused, ["/etc"])
        self.assertNotIn("/etc", mounts)
        # Kept mounted, the links into it are not.
        self.assertEqual(dmt3.kept_game(self.game), (self.game, ""))

    def test_the_song_list_is_read_as_root_only_when_the_servers_own_user_cannot(self):
        if os.getuid() == dmt3.SERVER_UID:
            self.skipTest("run as the server's own user, every file here is its own")

        def user_of(command):
            return command[command.index("--user") + 1] if "--user" in command else "the image's own"
        # A game folder anyone may read (and the folder its links lead into): read as the image's own user.
        self.assertEqual(user_of(dmt3.catalog_command(self.game)), "the image's own")
        # A folder on the way only its owner may enter: root, to read it (the server then writes as the data folder's
        # owner alone).
        os.chmod(os.path.join(self.game, "pack"), 0o700)
        self.assertEqual(user_of(dmt3.catalog_command(self.game)), "root")
        os.chmod(os.path.join(self.game, "pack"), 0o755)
        # A split archive anyone may read, every part of it: its own user; one part only its owner reads: root.
        downloads = os.path.join(self.tmp, "downloads")
        os.makedirs(downloads)
        for part in ("001", "002"):
            with open(os.path.join(downloads, "technika.7z." + part), "wb") as f:
                f.write(b"7z\xbc\xaf\x27\x1c" + bytes(26))
        first = os.path.join(downloads, "technika.7z.001")
        self.assertEqual(user_of(dmt3.catalog_command(first)), "the image's own")
        os.chmod(os.path.join(downloads, "technika.7z.002"), 0o600)
        self.assertEqual(user_of(dmt3.catalog_command(first)), "root")
        os.chmod(os.path.join(downloads, "technika.7z.002"), 0o644)
        # --save into a folder the server's own user cannot write: root; one open to anyone: its own user.
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        os.chmod(out, 0o755)
        self.assertEqual(user_of(dmt3.catalog_command(first, save=out)), "root")
        os.chmod(out, 0o777)
        self.assertEqual(user_of(dmt3.catalog_command(first, save=out)), "the image's own")

    def test_whether_the_servers_own_user_can_read_the_folder(self):
        self.assertTrue(dmt3.server_can_read(self.game))
        os.chmod(os.path.join(self.store, "Big.pak"), 0o600)
        # Owned by someone else than the server's user (unless the tests run as it).
        self.assertEqual(dmt3.server_can_read(self.game), os.stat(os.path.join(self.store, "Big.pak")).st_uid ==
                         dmt3.SERVER_UID)

    def test_the_env_file_keeps_other_lines_and_quotes_paths_as_they_are(self):
        path = os.path.join(self.tmp, ".env")
        with open(path, "w") as f:
            f.write("# mine\nOTHER=1\nGAME_DIR=/old\n")
        with mock.patch.object(dmt3, "ENV_FILE", path):
            dmt3.write_env({"GAME_DIR": "/games/made up (1) $HOME", "GAME_LINKS": None})
            self.assertEqual(dmt3.read_env(), {"OTHER": "1", "GAME_DIR": "/games/made up (1) $HOME"})
            with open(path) as f:
                self.assertEqual(f.read(), "# mine\nOTHER=1\nGAME_DIR='/games/made up (1) $HOME'\n")
            with self.assertRaises(ValueError):
                dmt3.write_env({"GAME_DIR": "/games/it's"})

    def test_the_address_chosen_for_the_players_is_kept_for_the_server(self):
        # An address of this PC as the wizard lists them, a name, or a whole address behind a proxy: each as the
        # site's address a player opens, with its last slash.
        self.assertEqual(dmt3.site_address("192.168.0.5"), "http://192.168.0.5:4730/")
        self.assertEqual(dmt3.site_address(" dmt3.example "), "http://dmt3.example:4730/")
        self.assertEqual(dmt3.site_address("https://dmt3.example"), "https://dmt3.example/")
        path = os.path.join(self.tmp, ".env")
        with open(path, "w") as f:
            f.write("GAME_DIR='/games/made-up'\n")
        with mock.patch.object(dmt3, "ENV_FILE", path):
            dmt3.keep_address("192.168.0.5")
            # Beside the game folder kept before it, in the file Compose reads (compose.yaml hands it to the server).
            self.assertEqual(dmt3.read_env(), {"GAME_DIR": "/games/made-up", "SITE_ADDRESS": "http://192.168.0.5:4730/"})
            dmt3.FrontDoor().keep_address("10.0.0.7")
            self.assertEqual(dmt3.read_env()["SITE_ADDRESS"], "http://10.0.0.7:4730/")
        self.assertEqual(dmt3.parser().parse_args(["setup", "--address", "192.168.0.5"]).address, "192.168.0.5")
        self.assertIsNone(dmt3.parser().parse_args(["setup"]).address)

    def test_status_ends_with_where_the_site_is(self):
        published = (0, "0.0.0.0:4730\n")
        with mock.patch.object(dmt3, "run", return_value=published), \
                mock.patch.object(dmt3, "lan_addresses", return_value=[("192.168.0.5", "eth0"), ("127.0.0.1", "")]):
            # The address kept at setup first (the one to open and to send), then this PC's own.
            # (The admin pages' line under it: AdminSiteTest says each of its kinds.)
            admin = "\nThe admin pages: http://127.0.0.1:4731/ (this PC only)."
            with mock.patch.object(dmt3, "read_env", return_value={"SITE_ADDRESS": "https://dmt3.example/"}):
                self.assertEqual(dmt3.site_lines(),
                                 "The site: https://dmt3.example/ (on this PC also http://127.0.0.1:4730/)." + admin)
            # None kept: this PC's address on its network.
            with mock.patch.object(dmt3, "read_env", return_value={}):
                self.assertEqual(dmt3.site_lines(),
                                 "The site: http://192.168.0.5:4730/ (on this PC also http://127.0.0.1:4730/)." + admin)
            # An address of this PC alone is said as that.
            with mock.patch.object(dmt3, "read_env", return_value={"SITE_ADDRESS": "http://127.0.0.1:4730/"}):
                self.assertEqual(dmt3.site_lines(), "The site: http://127.0.0.1:4730/ (this PC only)." + admin)
        with mock.patch.object(dmt3, "run", return_value=published), mock.patch.object(dmt3, "read_env", return_value={}), \
                mock.patch.object(dmt3, "lan_addresses", return_value=[("127.0.0.1", "this PC only")]):
            self.assertEqual(dmt3.site_lines(), "The site: http://127.0.0.1:4730/ (this PC only)." + admin)
        # The server down: its port is not published, and there is no site to name.
        with mock.patch.object(dmt3, "run", return_value=(1, "")):
            self.assertIsNone(dmt3.site_lines())
        # status says it last, after the container's state and the health.
        said = []
        with mock.patch.object(dmt3, "run", return_value=(0, "")), mock.patch.object(dmt3, "cmd_check", return_value=0), \
                mock.patch.object(dmt3, "site_lines", return_value="The site: X"), \
                mock.patch.object(dmt3, "say", said.append):
            self.assertEqual(dmt3.main(["status"]), 0)
        self.assertEqual(said, ["The site: X"])

    def test_the_help_keeps_a_files_name_whole(self):
        import contextlib
        import io
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"COLUMNS": "80"}), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit):
            dmt3.parser().parse_args(["catalog", "--help"])
        text = out.getvalue()
        # Broken at spaces only: the file's name (and a flag's) is never cut at a hyphen.
        self.assertIn("opendmt3-song-list.zip", text)
        self.assertNotRegex(text, r"opendmt3-\n|song-\n")
        # An account's ID is for the site and the launcher (the PC client logs in by card: nothing is typed at it).
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            dmt3.parser().parse_args(["add-player", "--help"])
        self.assertIn("the account's ID, for the site and the launcher", " ".join(out.getvalue().split()))


class CatalogFormsTest(unittest.TestCase):
    """./dmt3 catalog with an archive or a song list: its folder mounted read-only (where a split archive's other
    parts are), --save writing a song list into a folder mounted for it, an archive's password passed by the
    environment's name alone, and an archive this PC has no 7-Zip for left to the server's own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.tmp)
        self.archive = os.path.join(self.tmp, "downloads", "technika.7z")
        os.makedirs(os.path.dirname(self.archive))
        with open(self.archive, "wb") as f:
            # The first bytes of a 7z archive: an archive by its content, whatever this PC can open.
            f.write(b"7z\xbc\xaf\x27\x1c" + bytes(26))

    def test_a_file_is_mounted_with_its_folder_and_save_writes_into_a_folder_of_its_own(self):
        command = dmt3.catalog_command(self.archive)
        folder = os.path.dirname(self.archive)
        self.assertIn("%s:%s:ro" % (folder, folder), command)
        self.assertEqual(command[-3:], ["--catalog", self.archive, "--setup-only"])
        out = os.path.join(self.tmp, "out", "opendmt3-song-list.zip")
        os.makedirs(os.path.dirname(out))
        command = dmt3.catalog_command(self.archive, save=out)
        self.assertIn("%s:%s" % (os.path.dirname(out), os.path.dirname(out)), command)
        self.assertEqual(command[-4:], ["--catalog", self.archive, "--save", out])
        self.assertNotIn(dmt3.PASSWORD_ENV, command)
        # A password goes in by the environment's name alone, never its value on the command line.
        with mock.patch.dict(os.environ, {dmt3.PASSWORD_ENV: "made-up"}):
            command = dmt3.catalog_command(self.archive)
        self.assertEqual(command[command.index("-e") + 1], dmt3.PASSWORD_ENV)
        self.assertNotIn("made-up", " ".join(command))

    def test_an_archive_this_pc_cannot_open_is_left_to_the_servers_own_7zip(self):
        from opendmt3.server.services import sources
        with mock.patch.object(sources, "seven_zip", lambda: None), mock.patch.object(dmt3, "docker_ready",
                                                                                    lambda: True), \
                mock.patch.object(dmt3, "run", return_value=(0, "")) as ran, \
                mock.patch.object(dmt3, "is_running", lambda: False), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(dmt3.main(["catalog", self.archive, "--save", self.tmp]), 0)
        self.assertIn("the server's own 7-Zip", out.getvalue())
        self.assertEqual(ran.call_args[0][0][-4:], ["--catalog", self.archive, "--save", self.tmp])


class PiecesTest(unittest.TestCase):
    def test_a_published_port_is_reached_at_an_address_of_this_pc(self):
        self.assertEqual(dmt3.published("0.0.0.0:4730\n"), ("127.0.0.1", 4730))
        self.assertEqual(dmt3.published("[::]:4725"), ("127.0.0.1", 4725))
        self.assertEqual(dmt3.published("127.0.0.1:14730"), ("127.0.0.1", 14730))

    def test_a_port_is_taken_only_by_a_listener(self):
        import socket
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("0.0.0.0", 0))
            listener.listen()
            port = listener.getsockname()[1]
            self.assertFalse(dmt3.port_free(port))
            # A connection left closing (TIME_WAIT on this side) once the listener is gone holds no port.
            client = socket.create_connection(("127.0.0.1", port))
            accepted, _ = listener.accept()
            accepted.close()
            client.close()
        self.assertTrue(dmt3.port_free(port))

    def test_only_the_known_lint_line_is_let_through(self):
        known = "opendmt3/client/updates.py:89:9 'velopack' imported but unused\n"
        self.assertEqual(dmt3.unexpected_lint(known), [])
        self.assertEqual(dmt3.unexpected_lint(known + "dmt3:3:1 'os' imported but unused\n"),
                         ["dmt3:3:1 'os' imported but unused"])

    def test_compose_yaml_names_what_the_front_door_uses(self):
        with open(os.path.join(ROOT, "compose.yaml"), encoding="utf-8") as f:
            text = f.read()
        # The project's name gives the data volume its name (doctor looks for PROJECT_data).
        self.assertRegex(text, r"(?m)^name: %s$" % dmt3.PROJECT)
        self.assertRegex(text, r"(?m)^  %s:$" % dmt3.SERVICE)
        # The image by its variable, the published one of this version by default (the release's, moved with it).
        self.assertIn("image: ${%s:-%s}" % (dmt3.IMAGE_ENV, dmt3.published_image()), text)
        from opendmt3 import __version__
        self.assertEqual(dmt3.published_image(), "ghcr.io/kanggu12/opendmt3-server:" + __version__)
        # Each port the same inside and out, the one .env keeps (./dmt3 ports) or the usual one, told to the server.
        for name, port in ((dmt3.GAME_PORT_ENV, dmt3.GAME_PORT), (dmt3.WEB_PORT_ENV, dmt3.WEB_PORT)):
            self.assertIn('"${%s:-%d}:${%s:-%d}"' % (name, port, name, port), text)
        self.assertIn("OPENDMT3_GAME_PORT: ${GAME_PORT:-4725}", text)
        self.assertIn("OPENDMT3_WEB_PORT: ${WEB_PORT:-4730}", text)
        # The game folder kept mounted: read-only, at its own path, and told to the server.
        self.assertIn("OPENDMT3_GAME: ${GAME_DIR:-}", text)
        # The site's address for players, told to the server (its --site-address reads it).
        self.assertIn("OPENDMT3_SITE_ADDRESS: ${SITE_ADDRESS:-}", text)
        for name in ("GAME_DIR", "GAME_LINKS"):
            self.assertRegex(text, r"source: \$\{%s:-[^}]+\}\n\s+target: \$\{%s:-[^}]+\}\n\s+read_only: true"
                             % (name, name))


class RecordedDocker(unittest.TestCase):
    """.env, the Caddyfile's folder and the clone's folder are the test's own; nothing runs Docker: every command is
    recorded, and Docker's answers are made up (by the start of the command, in self.answers)."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.folder)
        # Commands run, in order; the images Docker has; what each command answers (by its first words).
        self.ran, self.images, self.answers = [], set(), {}
        patches = [mock.patch.object(dmt3, "ENV_FILE", os.path.join(self.folder, ".env")),
                   mock.patch.object(dmt3, "EDGE_DIR", os.path.join(self.folder, ".edge")),
                   mock.patch.object(dmt3, "run", side_effect=self.fake_run),
                   mock.patch.object(dmt3, "has_image", side_effect=lambda name: name in self.images),
                   mock.patch.object(dmt3, "docker_ready", return_value=True),
                   mock.patch.object(dmt3, "default_installer", return_value=None),
                   mock.patch.object(dmt3, "is_running", return_value=False),
                   mock.patch.dict(os.environ, {}, clear=False)]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        # The test's own environment must not choose the image.
        os.environ.pop(dmt3.IMAGE_ENV, None)
        self.said = []
        patcher = mock.patch.object(dmt3, "say", side_effect=self.said.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, cmd, capture=False):
        self.ran.append(cmd)
        if cmd[:2] == ["docker", "pull"]:
            # A pull brings the image.
            self.images.add(cmd[2])
        for start, answer in self.answers.items():
            if " ".join(cmd).startswith(start) or start in " ".join(cmd):
                return answer
        # The accounts' count, the server's own in its container (count_accounts: --count-accounts), prints how many
        # there are; any other command prints nothing.
        return 0, "0\n" if capture and "--count-accounts" in cmd else ""

    def env(self):
        """.env as written now."""
        return dmt3.read_env()


class WizardImageStepTest(RecordedDocker):
    """The wizard gets the server image in a process of its own (./dmt3 image, its first step): every step after it
    runs the image that step chose (a build of this clone, when the published one could not be pulled), never the
    published one the front door started with; one the person's own environment names stays theirs."""

    def setUp(self):
        # Each command with the image its environment names when it runs (this process's: Compose inherits it).
        self.under = []
        super().setUp()
        self.addCleanup(setattr, dmt3, "GIVEN_IMAGE", None)

    def fake_run(self, cmd, capture=False):
        self.under.append((cmd, os.environ.get(dmt3.IMAGE_ENV)))
        return super().fake_run(cmd, capture)

    def taken(self):
        """The wizard's answers as a person who takes every one as offered gives them (no song list, no installer)."""
        return SimpleNamespace(admin="boss", password=None, archive_password="", installer="none", accounts=0,
                               game_path=lambda: "", installer_path=lambda: "")

    def test_after_a_build_in_its_own_process_every_step_runs_the_built_image(self):
        # REPO-107
        # The start, in a clone between releases: no image named anywhere, the published one of this version.
        dmt3.take_image()
        self.assertEqual(os.environ[dmt3.IMAGE_ENV], dmt3.published_image())
        # The image step, a process of its own, could not pull it and built this clone's: .env names the build (the
        # environment it changed went away with it).
        dmt3.write_env({dmt3.IMAGE_ENV: dmt3.IMAGE})
        door = dmt3.FrontDoor()
        door.accounts()
        for key, _, cmd in door.plan(self.taken()):
            if key != "image":
                dmt3.run(cmd)
        steps = [image for cmd, image in self.under if cmd[:2] == ["docker", "compose"]]
        # The accounts counted, the data folder, the first account and the server itself: each on the build, none on
        # the published image (which Compose would go to pull, and could not).
        self.assertEqual(len(steps), 4)
        self.assertEqual(set(steps), {dmt3.IMAGE})

    def test_an_image_the_persons_environment_names_stays_theirs(self):
        # REPO-107
        os.environ[dmt3.IMAGE_ENV] = "registry.example.org/opendmt3-server:own"
        dmt3.take_image()
        dmt3.write_env({dmt3.IMAGE_ENV: dmt3.IMAGE})
        dmt3.FrontDoor().accounts()
        self.assertEqual(os.environ[dmt3.IMAGE_ENV], "registry.example.org/opendmt3-server:own")


class WizardDockerPageTest(unittest.TestCase):
    """The wizard's Docker page shows what stops a setup: an image not here yet is not that (the setup gets it), and
    the doctor's line for it, red with its fix ./dmt3 up, is left out of it; an image that is here is said so."""

    def checks(self, image_here):
        """FrontDoor.docker_checks() with the doctor's lines of a new PC: Docker ready, the image here or not."""
        image = (("image", True, "the server image X is here", None) if image_here else
                 ("image", False, "the server image X is not here yet", "./dmt3 up (it gets the image first)"))
        doctor = [("docker", True, "docker is installed", None), ("compose", True, "docker compose is installed", None),
                  image, ("port", True, "port 4725 is free", None),
                  ("volume", None, "the data folder is looked at once the image is built", None)]
        with mock.patch.object(dmt3, "doctor_checks", return_value=doctor):
            return dmt3.FrontDoor().docker_checks()

    def test_an_image_not_here_yet_is_no_failure_on_the_setups_own_page(self):
        # REPO-108
        self.assertEqual([c[0] for c in self.checks(image_here=False)], ["docker", "compose", "port"])
        self.assertEqual([c[0] for c in self.checks(image_here=True)], ["docker", "compose", "image", "port"])


class OperationsTest(RecordedDocker):
    """Running a server with ./dmt3, each case once wrong and kept from coming back: the setup's image, the players'
    address on a new port, the last backup's rights, Caddy's volumes on removal, the address after expose --off, the
    router's ports, and the setup's own failures."""

    def test_setup_gets_the_published_image_before_anything_runs_in_it(self):
        # Before: the accounts were counted in a container first, and Compose built this clone under the published
        # name to run it; the image step then found that tag and never pulled.
        dmt3.cmd_setup(args_of("setup", "--admin", "BOSS", "--password", "pass1234", "--no-start"))
        pull = self.ran.index(["docker", "pull", dmt3.published_image()])
        runs = [i for i, cmd in enumerate(self.ran) if cmd[:2] == ["docker", "compose"] and "run" in cmd]
        self.assertTrue(runs and min(runs) > pull, self.ran)
        # The image step is not run a second time as a command of its own.
        self.assertFalse([cmd for cmd in self.ran if cmd[1:3] == [os.path.join(ROOT, "dmt3"), "image"]])

    def test_a_local_build_never_carries_the_published_name(self):
        # compose.yaml has no recipe: a Compose command with the image missing pulls it, and never builds it under the
        # published name.
        with open(dmt3.COMPOSE_FILE, encoding="utf-8") as f:
            self.assertNotRegex(f.read(), r"(?m)^\s+build:")
        # The recipe is in a file of its own, which names what it builds as this clone's own.
        with open(dmt3.BUILD_FILE, encoding="utf-8") as f:
            recipe = f.read()
        self.assertIn("image: %s" % dmt3.IMAGE, recipe)
        self.assertIn("dockerfile: packaging/docker/Dockerfile", recipe)
        dmt3.cmd_image(args_of("image", "--build"))
        self.assertEqual(self.ran[-1], ["docker", "compose", "-f", dmt3.COMPOSE_FILE, "-f", dmt3.BUILD_FILE,
                                        "build", "server"])
        self.assertEqual(self.env()[dmt3.IMAGE_ENV], dmt3.IMAGE)

    def test_setup_says_which_step_failed(self):
        # Docker not answering: said so.
        with mock.patch.object(dmt3, "docker_ready", return_value=False), \
                self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            dmt3.cmd_setup(args_of("setup", "--no-start"))
        self.assertIn("Docker is not ready", err.getvalue())
        # The image cannot be had (no network, no build): said so, with no word of Docker not being ready.
        self.answers = {"docker pull": (1, ""), "docker compose -f %s -f %s build" % (dmt3.COMPOSE_FILE,
                                                                                     dmt3.BUILD_FILE): (1, "")}
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            dmt3.cmd_setup(args_of("setup", "--no-start"))
        self.assertIn("the server image", err.getvalue())
        self.assertNotIn("Docker is not ready", err.getvalue())
        # The accounts cannot be counted (a broken .env, say): Compose's own words, not Docker's readiness.
        self.images.add(dmt3.published_image())
        self.answers = {"--count-accounts": (1, "yaml: line 3: could not find expected ':'\n")}
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            dmt3.cmd_setup(args_of("setup", "--no-start"))
        self.assertIn("could not find expected", err.getvalue())
        self.assertNotIn("Docker is not ready", err.getvalue())

    def test_a_new_site_port_moves_the_players_address(self):
        dmt3.write_env({"SITE_ADDRESS": "http://192.168.0.5:4730/"})
        dmt3.cmd_ports(args_of("ports", "--web", "8080"))
        self.assertEqual(self.env()["SITE_ADDRESS"], "http://192.168.0.5:8080/")
        # Back to the usual port: the address follows again.
        dmt3.cmd_ports(args_of("ports", "--web", "4730"))
        self.assertEqual(self.env()["SITE_ADDRESS"], "http://192.168.0.5:4730/")
        # An address of its own, through a proxy (https, no port of the site's): it stays as it was given.
        dmt3.write_env({"SITE_ADDRESS": "https://dmt3.example.org/"})
        dmt3.cmd_ports(args_of("ports", "--web", "8080"))
        self.assertEqual(self.env()["SITE_ADDRESS"], "https://dmt3.example.org/")
        # setup --address with --web-port: the address on the new port.
        dmt3.cmd_ports(args_of("ports", "--web", "4730"))
        self.images.add(dmt3.published_image())
        dmt3.cmd_setup(args_of("setup", "--address", "192.168.0.9", "--web-port", "8090", "--no-start"))
        self.assertEqual(self.env()["SITE_ADDRESS"], "http://192.168.0.9:8090/")

    def test_the_last_backup_kept_on_removal_is_its_owners_alone(self):
        # The backup comes out of the volume as the container prints it.
        done = mock.Mock(returncode=0, stdout=b"SQLite format 3\x00 made-up")
        # Kept in the clone's folder: here the test's own.
        with mock.patch.object(dmt3.subprocess, "run", return_value=done), mock.patch.object(dmt3, "ROOT", self.folder):
            path = dmt3.last_backup_out()
        self.assertEqual(os.path.dirname(path), self.folder)
        if os.name != "nt":
            # Card numbers and password hashes are in it: read and written by its owner alone, as the database is.
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    @unittest.skipIf(os.name == "nt", "the container's own shell")
    def test_the_last_backup_is_made_of_whatever_database_the_server_serves_from(self):
        # REPO-121: the container's script run by this system's shell on a made-up /data, its server a stand-in that
        # makes a backup: SQLite's file there; none, as on a server that began on a database server, whose last start
        # is recorded; an empty folder (nothing to back up). Before, the second was taken for the third and its data
        # went with no backup.
        for files, code in ((["openDMT3.sqlite"], 0), (["database.json"], 0), ([], 3)):
            with self.subTest(files=files):
                data = tempfile.mkdtemp()
                self.addCleanup(__import__("shutil").rmtree, data)
                for name in files:
                    open(os.path.join(data, name), "w").close()
                os.mkdir(os.path.join(data, "bin"))
                server = os.path.join(data, "bin", "python")
                with open(server, "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\nmkdir -p %s/backups\nprintf 'SQLite format 3 made-up' > %s/backups/b.sqlite\n"
                            % (data, data))
                os.chmod(server, 0o755)
                ran = []
                real = __import__("subprocess").run

                def run(cmd, **kwargs):
                    script = __import__("re").sub(r"/data\b", data, cmd[-1])
                    done = real(["sh", "-c", script], stdout=dmt3.subprocess.PIPE, stderr=dmt3.subprocess.DEVNULL,
                                env=dict(os.environ, PATH=os.path.join(data, "bin") + os.pathsep + os.environ["PATH"]))
                    ran.append(done.returncode)
                    return done
                with mock.patch.object(dmt3.subprocess, "run", run), mock.patch.object(dmt3, "ROOT", self.folder):
                    path = dmt3.last_backup_out()
                self.assertEqual(ran, [code])
                self.assertEqual(path is None, code == 3)
                if path:
                    os.remove(path)

    def test_removal_with_the_data_takes_caddys_volumes_after_expose_off(self):
        # Exposed once, then --off: edge.yaml is no longer read, but Caddy's volumes (its certificates and its local
        # authority's key) are still there to go with the data.
        dmt3.write_env({"SITE_ADDRESS": "http://192.168.0.5:4730/"})
        left = ["opendmt3_edge-config\nopendmt3_edge-data\n"]

        def volumes(cmd, capture=False, stdin=None):
            if cmd[:3] == ["docker", "volume", "rm"]:
                left[0] = ""
            return (0, left[0]) if cmd[:3] == ["docker", "volume", "ls"] else self.fake_run(cmd, capture)
        with mock.patch.object(dmt3, "last_backup_out", return_value=None), mock.patch.object(dmt3, "run", volumes):
            self.assertEqual(dmt3.cmd_remove(args_of("remove", "--delete-data", "--yes")), 0)
        down = [cmd for cmd in self.ran if "down" in cmd][0]
        self.assertEqual(down, ["docker", "compose", "-f", dmt3.COMPOSE_FILE, "down", "--remove-orphans", "-v"])
        self.assertEqual(left, [""])
        self.assertIn("The server and its data are removed", " ".join(self.said))
        # A volume left behind is named, not said gone.
        self.ran.clear()
        self.said.clear()
        self.answers = {"docker volume ls": (0, "opendmt3_edge-data\n")}
        with mock.patch.object(dmt3, "last_backup_out", return_value=None):
            dmt3.cmd_remove(args_of("remove", "--delete-data", "--yes"))
        self.assertIn("opendmt3_edge-data", " ".join(self.said))
        self.assertNotIn("The server and its data are removed", " ".join(self.said))

    def test_a_server_of_another_project_s_name_takes_its_own_volumes_alone(self):
        # REPO-133: COMPOSE_PROJECT_NAME in .env, as Compose reads it. Before, the removal with the data deleted the
        # volumes of the server of the usual name, another one on the same Docker.
        here = {"opendmt3": ["opendmt3_data", "opendmt3_postgresql"],
                "second": ["second_data", "second_edge-data", "second_notes"]}

        def docker(cmd, capture=False, stdin=None):
            if cmd[:3] == ["docker", "volume", "rm"]:
                for name in cmd[3:]:
                    here[name.split("_")[0]].remove(name)
            if cmd[:3] == ["docker", "volume", "ls"]:
                # A project's by its label, or every one.
                return 0, "\n".join(here[cmd[-1].rsplit("=", 1)[1]] if "--filter" in cmd else sum(here.values(), [])) \
                    + "\n"
            return self.fake_run(cmd, capture)
        for said in ("COMPOSE_PROJECT_NAME=second\n", "export COMPOSE_PROJECT_NAME=\"second\" # this one\n"):
            with open(dmt3.ENV_FILE, "w", encoding="utf-8") as f:
                f.write(said)
            self.assertEqual(dmt3.project(), "second")
        with mock.patch.object(dmt3, "last_backup_out", return_value=None), mock.patch.object(dmt3, "run", docker):
            self.assertEqual(dmt3.cmd_remove(args_of("remove", "--delete-data", "--yes")), 1)
        # A volume the owner put beside the server's is said, never taken.
        self.assertEqual(here, {"opendmt3": ["opendmt3_data", "opendmt3_postgresql"], "second": ["second_notes"]})
        self.assertIn("Still on Docker: second_notes", self.said[-1])
        # This shell's name goes before .env's, as with Compose.
        dmt3.write_env({"COMPOSE_PROJECT_NAME": "second"})
        with mock.patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "third"}):
            self.assertEqual(dmt3.project(), "third")
        with mock.patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": ""}):
            self.assertEqual(dmt3.project(), dmt3.PROJECT)
        # Every volume the Compose files make is one the removal knows.
        made = set()
        for path in glob.glob(os.path.join(ROOT, "compose*.yaml")) + glob.glob(
                os.path.join(ROOT, "packaging", "docker", "*.yaml")):
            with open(path, encoding="utf-8") as f:
                found = re.search(r"^volumes:\n((?:  .*\n?)+)", f.read(), re.M)
            made |= set(re.findall(r"^  ([\w-]+):", found.group(1), re.M)) if found else set()
        self.assertEqual(made, set(dmt3.VOLUMES))

    def test_a_removal_that_keeps_the_data_says_every_volume_it_is_in(self):
        # REPO-142: with the database beside the server, the accounts are in its volume, not in the data folder's.
        self.answers["docker volume ls"] = (0, "opendmt3_data\nopendmt3_edge-data\nopendmt3_postgresql\n")
        self.assertEqual(dmt3.cmd_remove(args_of("remove")), 0)
        self.assertIn("its data stays in the volumes opendmt3_data and opendmt3_postgresql (", self.said[-1])
        self.answers["docker volume ls"] = (0, "opendmt3_data\n")
        dmt3.cmd_remove(args_of("remove"))
        self.assertIn("its data stays in the volume opendmt3_data (", self.said[-1])
        # Docker's own words when it cannot say are no volumes.
        self.answers["docker volume ls"] = (1, "Cannot connect to the Docker daemon\n")
        self.assertEqual(dmt3.volumes(), [])

    def test_env_is_read_as_compose_reads_it_and_a_line_its_owner_wrote_stays(self):
        # REPO-135: what Docker Compose 2 makes of each (its `config`); then a command that keeps the same password.
        # Before, a comment and the quotes became part of the value, and the line was written again with them in it.
        wrote = ("# the database's\n"
                 "DB_PASSWORD=\"by\\$hand\\\"pw\"  # mine\n"
                 "A='it\\'s'\nB=plain # note\nC=plain#note\nP=tab\t#kept\nD='a # b' # c\nE=\"a\\tb\\\\c\\xd\"\nF=#x\n"
                 "G=\"it's\"\nH=C:\\games\\new\nI='C:\\games\\new'\nexport J=q\nK='a\\\\'\n"
                 # A variable's value in the place of its name, but in single quotes: before, the name was read as it is,
                 # so a password with a $ in it was another one to ./dmt3 than to the server.
                 "L=pa$J.$$x$\nM=\"${J}-\\$J\"\nN='$J'\nO=${J:-r}${NONE:-s}${NONE}${J:+t}${NONE+u}\n"
                 "Q=${J:?why}${NONE:-$$${J}}$J\uac00\n")
        with open(dmt3.ENV_FILE, "w", encoding="utf-8") as f:
            f.write(wrote)
        self.assertEqual(self.env(), {
            "DB_PASSWORD": "by$hand\"pw", "A": "it's", "B": "plain", "C": "plain#note", "D": "a # b", "E": "a\tb\\c\\xd",
            "F": "#x", "G": "it's", "H": "C:\\games\\new", "I": "C:\\games\\new", "J": "q", "K": "a\\\\",
            "P": "tab\t#kept", "L": "paq.$x$", "M": "q-$J", "N": "$J", "O": "qst",
            "Q": "q$qq\uac00"})
        dmt3.write_env(dict(self.env(), LAYOUT="split"))
        with open(dmt3.ENV_FILE, encoding="utf-8") as f:
            self.assertTrue(f.read().startswith(wrote))
        dmt3.write_env({"LAYOUT": None, "J": "r"})
        with open(dmt3.ENV_FILE, encoding="utf-8") as f:
            self.assertEqual(f.read().replace("J='r'", "export J=q"), wrote)

    def test_a_container_that_dies_at_every_start_is_never_ready(self):
        # REPO-134: Docker says it runs, with no health yet, for a moment after each of its starts. Before, a look in
        # one of those said the server was up.
        looks = {"again and again": [("running", ""), ("restarting", "")] * 40,
                 "up after two": [("running", ""), ("restarting", ""), ("restarting", ""), ("running", ""),
                                  ("running", "starting"), ("running", "healthy")],
                 "stopped": [("running", "starting"), ("exited", "")]}
        for name, ready in (("again and again", False), ("up after two", True), ("stopped", False)):
            states, clock = iter(looks[name]), iter(range(0, 1000, 2))
            with self.subTest(name), mock.patch.object(dmt3, "compose_states", lambda files: {"server": next(states)}):
                self.assertIs(dmt3.wait_healthy(["server"], 180, clock=lambda: next(clock), nap=lambda s: None), ready)
                # Given up within a minute, its time not waited out.
                self.assertLess(next(clock), 62)
        # One that was never made is waited for, then not ready.
        clock = iter(range(0, 1000, 2))
        with mock.patch.object(dmt3, "compose_states", return_value={}):
            self.assertFalse(dmt3.wait_healthy(["server"], 10, clock=lambda: next(clock), nap=lambda s: None))

    def test_expose_off_gives_back_the_address_setup_kept(self):
        dmt3.write_env({"SITE_ADDRESS": "http://192.168.0.5:4730/"})
        dmt3.cmd_expose(args_of("expose", "dmt3.example.org"))
        self.assertEqual(self.env()["SITE_ADDRESS"], "https://dmt3.example.org/")
        dmt3.cmd_expose(args_of("expose", "--off"))
        self.assertEqual(self.env().get("SITE_ADDRESS"), "http://192.168.0.5:4730/")
        # None kept before: none after.
        dmt3.write_env({"SITE_ADDRESS": None})
        dmt3.cmd_expose(args_of("expose", "dmt3.example.org"))
        dmt3.cmd_expose(args_of("expose", "--off"))
        self.assertIsNone(self.env().get("SITE_ADDRESS"))

    def test_the_router_line_names_caddys_own_ports(self):
        dmt3.write_env({"HTTP_PORT": "8081", "HTTPS_PORT": "8443"})
        dmt3.cmd_expose(args_of("expose", "dmt3.example.org"))
        line = [s for s in self.said if s.startswith("On the router")][0]
        self.assertIn("80 to this PC's 8081", line)
        self.assertIn("443 to its 8443", line)
        # The usual ports: the usual line.
        dmt3.write_env({"HTTP_PORT": None, "HTTPS_PORT": None})
        self.said.clear()
        dmt3.cmd_expose(args_of("expose", "dmt3.example.org"))
        self.assertIn("forward TCP 80 and 443 (Caddy)", [s for s in self.said if s.startswith("On the router")][0])


class AdminSiteTest(RecordedDocker):
    """The admin pages as a site of their own (docs/admin.md), on the distribution's side: compose.yaml publishes the
    admin port on this PC alone unless the owner opens it to the network (ADMIN_BIND), ./dmt3 ports keeps its number,
    the setup asks who may open it, expose --admin-public puts it behind Caddy, and ./dmt3 says where it is."""

    def test_compose_publishes_the_admin_port_on_this_pc_unless_opened(self):
        with open(dmt3.COMPOSE_FILE, encoding="utf-8") as f:
            text = f.read()
        # The PC's own address by default, the owner's choice in .env otherwise; the admin listener inside the
        # container on every address of the container (at the same port), so the published port reaches it.
        self.assertIn('"${ADMIN_BIND:-127.0.0.1}:${ADMIN_PORT:-4731}:${ADMIN_PORT:-4731}"', text)
        self.assertIn('OPENDMT3_ADMIN_HOST: "0.0.0.0"', text)
        # While exposed without --admin-public, Caddy's file keeps it on this PC too; with it, Caddy's own HTTPS for
        # the admin site takes the admin port, from every address.
        with open(dmt3.EDGE_FILE, encoding="utf-8") as f:
            self.assertIn('"${ADMIN_BIND:-127.0.0.1}:${ADMIN_PORT:-4731}:${ADMIN_PORT:-4731}"', f.read())
        with open(dmt3.EDGE_ADMIN_FILE, encoding="utf-8") as f:
            public = f.read()
        self.assertIn('"${ADMIN_PORT:-4731}:%d"' % dmt3.EDGE_ADMIN_PORT, public)
        self.assertNotIn("127.0.0.1}:${ADMIN_PORT", public)
        # Behind Caddy the plain admin listener is the container's own loopback's alone, as edge.yaml keeps the site's
        # (--web-host 127.0.0.1): Caddy shares that network and reaches it there, nothing else does.
        self.assertIn('OPENDMT3_ADMIN_HOST: "127.0.0.1"', public)

    def test_ports_keeps_the_admin_port_and_never_two_parts_on_one(self):
        dmt3.cmd_ports(args_of("ports", "--admin", "8731"))
        self.assertEqual(self.env()["ADMIN_PORT"], "8731")
        self.assertEqual(dmt3.admin_port(), 8731)
        self.assertIn("The admin pages' port: 8731", " ".join(self.said))
        # The usual one again: nothing kept for it.
        dmt3.cmd_ports(args_of("ports", "--admin", "4731"))
        self.assertNotIn("ADMIN_PORT", self.env())
        # The admin port on the site's: refused and undone.
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            dmt3.cmd_ports(args_of("ports", "--admin", "4730"))
        self.assertNotIn("ADMIN_PORT", self.env())

    def test_ports_keep_clear_of_the_containers_own(self):
        # The admin listener has the admin port inside the container too (the same number as here): with the admin
        # port moved, the site may have 4731, and no part may have the admin port.
        dmt3.cmd_ports(args_of("ports", "--admin", "8731"))
        dmt3.cmd_ports(args_of("ports", "--web", "4731"))
        self.assertEqual(self.env()["WEB_PORT"], "4731")
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            dmt3.cmd_ports(args_of("ports", "--game", "8731"))
        self.assertNotIn("GAME_PORT", self.env())
        self.assertIn("each part needs a port of its own", err.getvalue())
        self.assertIn("port 8731 is the game's and the admin pages' at once", err.getvalue())
        # A refusal gives back the port kept before it, not the usual one.
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            dmt3.cmd_ports(args_of("ports", "--web", "8731"))
        self.assertEqual(self.env()["WEB_PORT"], "4731")
        # Exposed with --admin-public: nor Caddy's own ports there (80, 443, and 4732 for the admin pages), the admin
        # pages' among them.
        dmt3.write_env({"EDGE_NAME": "dmt3.example.org", "EDGE_ADMIN": "public"})
        for option, taken in (("--game", "4732"), ("--game", "443"), ("--admin", "4732")):
            err = io.StringIO()
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
                dmt3.cmd_ports(args_of("ports", option, taken))
            self.assertIn("Caddy's", err.getvalue())
            self.assertNotIn("GAME_PORT", self.env())
        self.assertEqual(self.env()["ADMIN_PORT"], "8731")

    def test_setup_asks_who_may_open_the_admin_pages(self):
        self.images.add(dmt3.published_image())
        dmt3.cmd_setup(args_of("setup", "--admin-network", "yes", "--no-start"))
        self.assertEqual(self.env()["ADMIN_BIND"], "0.0.0.0")
        # Back to this PC alone: the usual, so nothing kept.
        dmt3.cmd_setup(args_of("setup", "--admin-network", "no", "--no-start"))
        self.assertNotIn("ADMIN_BIND", self.env())
        # .env says what each key is, above it.
        dmt3.write_env({"ADMIN_BIND": "0.0.0.0"})
        with open(dmt3.ENV_FILE, encoding="utf-8") as f:
            lines = f.read().splitlines()
        at = lines.index("ADMIN_BIND='0.0.0.0'")
        self.assertTrue(lines[at - 1].startswith("# ") and "admin pages" in lines[at - 1], lines)
        # Taken out, its note goes with it.
        dmt3.write_env({"ADMIN_BIND": None})
        with open(dmt3.ENV_FILE, encoding="utf-8") as f:
            self.assertNotIn("admin pages", f.read())

    def test_the_lines_say_where_the_admin_pages_are(self):
        published = {"4730": "0.0.0.0:4730", "4731": "127.0.0.1:4731"}

        def port_answer(cmd, capture=False):
            self.ran.append(cmd)
            if "port" in cmd:
                return 0, published.get(cmd[-1], "") + "\n"
            return 0, ""
        with mock.patch.object(dmt3, "run", side_effect=port_answer), \
                mock.patch.object(dmt3, "lan_addresses", return_value=[("192.168.0.5", "eth0")]), \
                mock.patch.object(dmt3, "is_running", return_value=True):
            lines = dmt3.site_lines()
            self.assertIn("The admin pages: http://127.0.0.1:4731/ (this PC only).", lines)
            # Opened to the network: the network's address, and this PC's.
            dmt3.write_env({"ADMIN_BIND": "0.0.0.0"})
            published["4731"] = "0.0.0.0:4731"
            self.assertIn("The admin pages: http://192.168.0.5:4731/ (on this PC also http://127.0.0.1:4731/).",
                          dmt3.site_lines())
            # Behind Caddy with --admin-public: its HTTPS address at the name.
            dmt3.write_env({"EDGE_NAME": "dmt3.example.org", "EDGE_ADMIN": "public"})
            self.assertIn("The admin pages: https://dmt3.example.org:4731/ (through Caddy).", dmt3.site_lines())

    def test_expose_admin_public_puts_the_admin_site_behind_caddy(self):
        with mock.patch.object(dmt3, "is_running", return_value=True):
            dmt3.cmd_expose(args_of("expose", "dmt3.example.org", "--admin-public"))
        with open(os.path.join(self.folder, ".edge", "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        # Its own HTTPS port on the same name, in front of the admin listener.
        self.assertIn("dmt3.example.org:%d {" % dmt3.EDGE_ADMIN_PORT, caddy)
        self.assertIn("reverse_proxy 127.0.0.1:4731", caddy)
        self.assertEqual(self.env()["EDGE_ADMIN"], "public")
        up = [cmd for cmd in self.ran if "up" in cmd][0]
        self.assertEqual(up[:8], ["docker", "compose", "-f", dmt3.COMPOSE_FILE, "-f", dmt3.EDGE_FILE, "-f",
                                  dmt3.EDGE_ADMIN_FILE])
        self.assertIn("The admin pages: https://dmt3.example.org:4731/", " ".join(self.said))
        # An address: the admin block is the address's too, given to visitors that name no site.
        dmt3.cmd_expose(args_of("expose", "192.168.0.5", "--local-ca", "--admin-public"))
        with open(os.path.join(self.folder, ".edge", "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        self.assertIn("default_sni 192.168.0.5", caddy)
        self.assertIn("192.168.0.5:%d {" % dmt3.EDGE_ADMIN_PORT, caddy)
        self.assertEqual(caddy.count("tls internal"), 2)
        # Without --admin-public, nothing of the admin site behind Caddy, and .env says so.
        self.ran.clear()
        dmt3.cmd_expose(args_of("expose", "dmt3.example.org"))
        with open(os.path.join(self.folder, ".edge", "Caddyfile"), encoding="utf-8") as f:
            self.assertNotIn(":%d {" % dmt3.EDGE_ADMIN_PORT, f.read())
        self.assertNotIn("EDGE_ADMIN", self.env())
        self.assertNotIn(dmt3.EDGE_ADMIN_FILE, " ".join(" ".join(cmd) for cmd in self.ran))
        # --off: neither.
        dmt3.cmd_expose(args_of("expose", "--off"))
        self.assertNotIn("EDGE_ADMIN", self.env())

    def test_check_and_doctor_look_at_the_admin_port(self):
        def answer(cmd, capture=False):
            self.ran.append(cmd)
            if "port" in cmd:
                return 0, {"4730": "0.0.0.0:4730", "4725": "0.0.0.0:4725", "4731": "127.0.0.1:4731"}.get(cmd[-1],
                                                                                                         "") + "\n"
            return 0, ""
        asked = []
        with mock.patch.object(dmt3, "run", side_effect=answer), \
                mock.patch.object(dmt3, "check_health", side_effect=lambda h, p, what="the site": asked.append(
                    (h, p, what)) or True), \
                mock.patch.object(dmt3, "check_connect", return_value=True):
            self.assertEqual(dmt3.cmd_check(None), 0)
        # The site's health and the admin site's, each where it is published.
        self.assertEqual(asked, [("127.0.0.1", 4730, "the site"), ("127.0.0.1", 4731, "the admin pages")])
        with mock.patch.object(dmt3, "port_free", return_value=True), mock.patch.object(dmt3, "chosen_image"), \
                mock.patch.object(dmt3.shutil, "which", return_value="/usr/bin/docker"):
            checks = dmt3.doctor_checks()
        self.assertIn("port 4731 is free", [text for _, _, text, _ in checks])

    def test_up_says_where_the_site_and_the_admin_pages_are(self):
        self.images.add(dmt3.published_image())
        with mock.patch.object(dmt3, "site_lines", return_value="The site: x.\nThe admin pages: y."):
            self.assertEqual(dmt3.cmd_up(args_of("up")), 0)
        self.assertIn("The admin pages: y.", " ".join(self.said))


class OperationsEdgesTest(RecordedDocker):
    """More of running a server with ./dmt3, each case once wrong and kept from coming back: what
    the container is told about the admin port, a site's or game's port of 4731 from before the admin pages, the
    image of a setup that could get none, an image older than its clone, the admin line's address, and Caddy's ports
    beside the admin port. .env, the Caddyfile's folder and Docker are the test's own, as in RecordedDocker."""

    def test_the_container_is_told_who_reaches_the_admin_port_and_where_it_is(self):
        with open(dmt3.COMPOSE_FILE, encoding="utf-8") as f:
            text = f.read()
        # The PC's side of the admin port (who reaches it, its number), which the server cannot see from inside.
        self.assertIn("OPENDMT3_ADMIN_HOST_BIND: ${ADMIN_BIND:-127.0.0.1}", text)
        self.assertIn("OPENDMT3_ADMIN_HOST_PORT: ${ADMIN_PORT:-4731}", text)
        # Behind Caddy with --admin-public: every address reaches it, at Caddy's HTTPS address for it.
        with open(dmt3.EDGE_ADMIN_FILE, encoding="utf-8") as f:
            public = f.read()
        self.assertIn('OPENDMT3_ADMIN_HOST_BIND: "0.0.0.0"', public)
        self.assertIn('OPENDMT3_ADMIN_ADDRESS: "https://${EDGE_NAME}:${ADMIN_PORT:-4731}/"', public)

    def test_the_admin_listener_has_the_admin_port_inside_the_container_too(self):
        # The same number inside and out, as the game's and the site's: a site's port of 4731 kept from before the
        # admin pages never meets the admin listener inside once the admin port is another.
        with open(dmt3.COMPOSE_FILE, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('"${ADMIN_BIND:-127.0.0.1}:${ADMIN_PORT:-4731}:${ADMIN_PORT:-4731}"', text)
        self.assertIn("OPENDMT3_ADMIN_PORT: ${ADMIN_PORT:-4731}", text)
        with open(dmt3.EDGE_FILE, encoding="utf-8") as f:
            self.assertIn('"${ADMIN_BIND:-127.0.0.1}:${ADMIN_PORT:-4731}:${ADMIN_PORT:-4731}"', f.read())
        # Behind Caddy, Caddy reaches it there, and follows it when the admin port moves.
        with mock.patch.object(dmt3, "is_running", return_value=False):
            dmt3.cmd_expose(args_of("expose", "dmt3.example.org", "--admin-public"))
            dmt3.cmd_ports(args_of("ports", "--admin", "8731", "--web", "8080"))
        with open(os.path.join(self.folder, ".edge", "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        self.assertIn("reverse_proxy 127.0.0.1:8731", caddy)
        self.assertIn("reverse_proxy 127.0.0.1:8080", caddy)
        self.assertNotIn("127.0.0.1:4731", caddy)
        # Two ports swapped at once never leave both upstreams on one.
        with mock.patch.object(dmt3, "is_running", return_value=False):
            dmt3.cmd_ports(args_of("ports", "--admin", "8080", "--web", "8731"))
        with open(os.path.join(self.folder, ".edge", "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        self.assertEqual(caddy.count("reverse_proxy 127.0.0.1:8731"), 1)
        self.assertEqual(caddy.count("reverse_proxy 127.0.0.1:8080"), 1)
        self.assertLess(caddy.index("reverse_proxy 127.0.0.1:8731"), caddy.index("reverse_proxy 127.0.0.1:8080"))

    def test_a_site_or_game_port_of_4731_from_before_moves_the_admin_pages_once(self):
        # A 0.3.1 .env: the site on 4731, no admin port kept. doctor names the clash first.
        dmt3.write_env({"WEB_PORT": "4731"})
        with mock.patch.object(dmt3, "port_free", return_value=True), mock.patch.object(dmt3, "chosen_image"), \
                mock.patch.object(dmt3.shutil, "which", return_value="/usr/bin/docker"):
            checks = dmt3.doctor_checks()
        clash = [(text, fix) for key, good, text, fix in checks if key == "port" and good is False]
        self.assertTrue(clash, checks)
        self.assertIn("4731", clash[0][0])
        self.assertIn("./dmt3 up", clash[0][1])
        # Each port looked at once, however many parts it is.
        self.assertEqual([text for _, _, text, _ in checks].count("port 4731 is free"), 1)
        # The first up picks the next port that is free and no part's (4732 is Caddy's own inside the container),
        # says so once, and the server starts.
        self.images.add(dmt3.published_image())
        with mock.patch.object(dmt3, "port_free", return_value=True):
            self.assertEqual(dmt3.cmd_up(args_of("up")), 0)
            self.assertEqual(self.env()["ADMIN_PORT"], "4733")
            said = [line for line in self.said if "4733" in line]
            self.assertEqual(len(said), 1, self.said)
            self.assertTrue([cmd for cmd in self.ran if "up" in cmd and cmd[:2] == ["docker", "compose"]])
            self.said.clear()
            dmt3.cmd_up(args_of("up"))
        self.assertFalse([line for line in self.said if "admin pages' port" in line], self.said)
        # A port another program holds is passed over too.
        dmt3.write_env({"ADMIN_PORT": None, "GAME_PORT": "4731", "WEB_PORT": None})
        with mock.patch.object(dmt3, "port_free", side_effect=lambda port: port != 4733):
            dmt3.cmd_up(args_of("up"))
        self.assertEqual(self.env()["ADMIN_PORT"], "4734")

    def test_doctor_names_every_part_two_share(self):
        # Caddy's HTTPS on this PC where the admin pages are: two parts on one port, named with their fix.
        dmt3.write_env({"EDGE_NAME": "dmt3.example.org", "HTTPS_PORT": "8443", "ADMIN_PORT": "8443"})
        with mock.patch.object(dmt3, "port_free", return_value=True), mock.patch.object(dmt3, "chosen_image"), \
                mock.patch.object(dmt3.shutil, "which", return_value="/usr/bin/docker"):
            checks = dmt3.doctor_checks()
        clash = [text for key, good, text, _ in checks if key == "port" and good is False]
        self.assertEqual(len(clash), 1, checks)
        self.assertIn("8443", clash[0])
        self.assertIn("Caddy", clash[0])
        self.assertIn("admin pages", clash[0])

    def test_expose_keeps_caddys_ports_and_the_admin_port_apart(self):
        # Kept before the site was exposed (80 was no part's then): expose refuses, and writes nothing.
        dmt3.write_env({"ADMIN_PORT": "80"})
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            dmt3.cmd_expose(args_of("expose", "dmt3.example.org"))
        self.assertIn("each part needs a port of its own", err.getvalue())
        self.assertNotIn("EDGE_NAME", self.env())
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".edge", "Caddyfile")))
        # Caddy's own port for the admin pages inside the container is no other part's either.
        dmt3.write_env({"ADMIN_PORT": "4732"})
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            dmt3.cmd_expose(args_of("expose", "dmt3.example.org", "--admin-public"))
        self.assertNotIn("EDGE_ADMIN", self.env())

    def test_a_setup_that_gets_no_image_names_none(self):
        # No pull, no build: .env names no image, so the next up cannot find an older one under that name.
        self.answers = {"docker pull": (1, ""), "build": (1, "")}
        with mock.patch.object(dmt3, "has_image", return_value=False):
            self.assertNotEqual(dmt3.cmd_image(argparse_namespace(build=False, published=False)), 0)
        self.assertNotIn(dmt3.IMAGE_ENV, self.env())
        self.assertNotEqual(os.environ.get(dmt3.IMAGE_ENV), dmt3.IMAGE)
        # A build that works names it, after it worked, with this clone's version as its label.
        self.answers = {}
        with mock.patch.object(dmt3, "has_image", return_value=False), \
                mock.patch.object(dmt3, "image_version", return_value=dmt3.version()):
            self.assertEqual(dmt3.cmd_image(argparse_namespace(build=True, published=False)), 0)
        self.assertEqual(self.env()[dmt3.IMAGE_ENV], dmt3.IMAGE)
        with open(dmt3.BUILD_FILE, encoding="utf-8") as f:
            self.assertIn("org.opencontainers.image.version", f.read())

    def test_an_image_older_than_this_clone_is_refused_and_said(self):
        dmt3.write_env({dmt3.IMAGE_ENV: dmt3.IMAGE})
        os.environ[dmt3.IMAGE_ENV] = dmt3.IMAGE
        self.images.add(dmt3.IMAGE)
        for argv in (("up",), ("up", "--no-build")):
            self.ran.clear()
            err = io.StringIO()
            with mock.patch.object(dmt3, "version", return_value="0.4.0"), \
                    mock.patch.object(dmt3, "image_version", return_value="0.3.1"), \
                    contextlib.redirect_stderr(err):
                code = dmt3.cmd_up(args_of(*argv))
            words = " ".join(self.said) + err.getvalue()
            self.assertNotEqual(code, 0, argv)
            self.assertIn("0.3.1", words)
            self.assertIn("./dmt3 image --build", words)
            # Nothing started from it.
            self.assertFalse([cmd for cmd in self.ran if "up" in cmd and cmd[:2] == ["docker", "compose"]], argv)
        # This version's, or a newer one's, runs.
        for found in ("0.4.0", "0.4.1"):
            self.ran.clear()
            with mock.patch.object(dmt3, "version", return_value="0.4.0"), \
                    mock.patch.object(dmt3, "image_version", return_value=found):
                self.assertEqual(dmt3.cmd_up(args_of("up")), 0, found)

    def test_an_images_version_is_its_label_else_its_own_package(self):
        # The label first (the published images' and ./dmt3's builds'), else the package inside it says.
        self.answers = {"docker image inspect": (0, "0.4.0\n")}
        self.assertEqual(dmt3.image_version("x"), "0.4.0")
        self.answers = {"docker image inspect": (0, "<no value>\n"), "docker run": (0, "0.3.1\n")}
        self.assertEqual(dmt3.image_version("x"), "0.3.1")
        run = [cmd for cmd in self.ran if cmd[:2] == ["docker", "run"]][-1]
        # Asked with no network and nothing kept.
        self.assertIn("--rm", run)
        self.assertIn("none", run)
        self.answers = {"docker image inspect": (0, "\n"), "docker run": (1, "")}
        self.assertIsNone(dmt3.image_version("x"))
        # Never pulled for the question: an image that is not here tells nothing, and is not run.
        self.assertIn("never", run)
        self.ran.clear()
        self.answers = {"docker image inspect": (1, "")}
        self.assertIsNone(dmt3.image_version("x"))
        self.assertFalse([cmd for cmd in self.ran if cmd[:2] == ["docker", "run"]])

    def test_the_admin_line_names_the_address_players_were_given(self):
        # Opened to the network, on a PC with two networks: the one the owner chose for the players.
        dmt3.write_env({"ADMIN_BIND": "0.0.0.0", "SITE_ADDRESS": "http://10.0.0.7:4730/"})
        with mock.patch.object(dmt3, "lan_addresses", return_value=[("192.168.0.5", "eth0"), ("10.0.0.7", "eth1")]):
            self.assertEqual(dmt3.admin_line(), "The admin pages: http://10.0.0.7:4731/ (on this PC also "
                                                 "http://127.0.0.1:4731/).")
            # None chosen: the PC's first.
            dmt3.write_env({"SITE_ADDRESS": None})
            self.assertIn("http://192.168.0.5:4731/", dmt3.admin_line())



class KoreanChecksTest(unittest.TestCase):
    """./dmt3's checks, which the setup wizard's first page shows, in Korean on a system shown in Korean (the setup's
    words made to say so), each with its fix; and a clash of two parts on one port named in Korean."""

    def setUp(self):
        korean = mock.patch.object(dmt3.words(), "language", return_value="ko")
        korean.start()
        self.addCleanup(korean.stop)

    def test_no_docker_is_said_in_korean_with_its_fix(self):
        with mock.patch.object(dmt3.shutil, "which", return_value=None):
            checks = dmt3.doctor_checks()
        self.assertEqual(checks, [("docker", False, "docker가 설치되어 있지 않습니다",
                                   "Docker Engine(Linux)이나 Docker Desktop(Windows, macOS)을 설치하세요")])

    def test_a_clash_names_its_parts_in_korean(self):
        self.assertEqual(dmt3.clash_words(4731, ["the site's", "the admin pages'"], dmt3.tr),
                         "포트 4731: 사이트, 관리 페이지 모두 이 포트를 씁니다")
        # Without the words' language, the English every other command line says.
        self.assertEqual(dmt3.clash_words(4731, ["the site's", "the admin pages'"]),
                         "port 4731 is the site's and the admin pages' at once")


class SplitMountsTest(unittest.TestCase):

    def test_the_site_and_admin_services_have_the_client_data_the_one_process_has(self):
        # SPLIT-35: the client data kept mounted (GAME_DIR): the song list is read from it on the admin pages and by
        # the site's API, so both services mount it as the one process does (before, neither did).
        def lines(path, start, end):
            with open(os.path.join(ROOT, path), encoding="utf-8") as f:
                text = f.read().split("\n%s\n" % start, 1)[1].split(end, 1)[0]
            return [line.strip() for line in text.split("\n") if line.strip() and not line.strip().startswith("#")]
        one = lines("compose.yaml", "    volumes:", "\n\n")
        self.assertEqual(sum("GAME_DIR" in line or "GAME_LINKS" in line for line in one), 4)
        self.assertEqual(lines("compose.split.yaml", "x-with-client-data: &with-client-data", "\nx-"), one)
        for name, after in (("site", "\n  admin:"), ("admin", "\nvolumes:")):
            service = lines("compose.split.yaml", "  %s:" % name, after)
            self.assertIn("volumes: *with-client-data", service)
            self.assertIn("OPENDMT3_GAME: ${GAME_DIR:-}", service)


class LayoutTest(RecordedDocker):
    """SPLIT-24: ./dmt3 layout. Every command follows the layout .env keeps (compose.split.yaml and the database beside
    them, the data's commands in the admin service); layout split makes the database beside the server (its password
    made, .env its owner's alone), moves the data with the server's own --switch-only (the one process stopped for
    it), starts the three and waits for them; a move that fails puts .env and the one process back as they were;
    layout one goes back on the same database; expose refuses apart."""

    def healthy(self, *services):
        # Compose's answer to ps --format json: each service running with its health check passed.
        import json
        self.answers["ps --all --format json"] = (0, "\n".join(json.dumps({"Service": s, "State": "running",
                                                                            "Health": "healthy"}) for s in services))

    def files(self, cmd):
        return [cmd[i + 1] for i, word in enumerate(cmd) if word == "-f"]

    def test_split_moves_the_data_starts_the_three_and_one_goes_back(self):
        split, beside = os.path.join(ROOT, "compose.split.yaml"), os.path.join(ROOT, "packaging", "docker",
                                                                               "postgres.yaml")
        self.healthy("db", "server", "game", "site", "admin")
        # The switch's words, then its log's line of the same (stderr, after them in the captured output).
        self.answers["--switch-only"] = (0, "Switched to postgresql://opendmt3@db:5432/opendmt3: 42 rows copied in "
                                            "0.4 s (backup opendmt3-backup-20261201-120000-switch.sqlite).\n"
                                            "2026-12-01 12:00:00,000 INFO Switched to postgresql://opendmt3@db:5432/"
                                            "opendmt3 (password set): 42 rows copied in 0.4 s\n")
        with mock.patch.object(dmt3, "is_running", return_value=True):
            self.assertEqual(dmt3.main(["layout", "split"]), 0)
        env = self.env()
        self.assertEqual((env["LAYOUT"], env["DATABASE_BESIDE"], env["DATABASE_URL"]),
                         ("split", "postgresql", "postgresql://opendmt3@db:5432/opendmt3"))
        self.assertRegex(env["DB_PASSWORD"], r"^[0-9a-f]{32}$")
        if os.name != "nt":
            self.assertEqual(os.stat(dmt3.ENV_FILE).st_mode & 0o777, 0o600)
        ran = [" ".join(cmd) for cmd in self.ran]
        # The database first, then the one process stopped, the move in it, its container gone, the three up.
        order = [next(i for i, c in enumerate(ran) if part in c) for part in
                 ("up -d --no-build --pull missing db", "stop server", "server --switch-only", "rm --stop --force server",
                  "up -d --no-build --pull never")]
        self.assertEqual(order, sorted(order))
        moved = next(cmd for cmd in self.ran if "--switch-only" in cmd)
        self.assertEqual(self.files(moved), [os.path.join(ROOT, "compose.yaml"), beside])
        last_up = [cmd for cmd in self.ran if "up" in cmd and "never" in cmd][-1]
        self.assertEqual(self.files(last_up), [split, beside])
        self.assertIn("4/4 Ready: game, site and admin healthy", " ".join(self.said))
        # The switch's own words under its step, wrapped in a terminal's 80 columns.
        moved = next(line for line in self.said if line.startswith("    Switched to"))
        self.assertTrue(moved.startswith("    Switched to postgresql://opendmt3@db:5432/opendmt3: 42 rows copied in "
                                         "0.4 s"), moved)
        self.assertTrue(all(len(line) <= 80 for line in moved.splitlines()))
        # Every command now: the split's files, the data's commands in the admin service, the three together.
        self.assertEqual(dmt3.service(), "admin")
        self.assertEqual(dmt3.simple_command(args_of("restart"), False)[-1], "restart")
        backup = dmt3.simple_command(args_of("backup"), True)
        self.assertEqual(backup[backup.index("python") - 1], "admin")
        self.assertEqual(dmt3.count_accounts()[-2:], ["admin", "--count-accounts"])
        err = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
            dmt3.main(["expose", "dmt3.example.org"])
        self.assertIn("./dmt3 layout one first", err.getvalue())
        # Back: the three gone, one process on the same database.
        del self.ran[:]
        self.assertEqual(dmt3.main(["layout", "one"]), 0)
        self.assertNotIn("LAYOUT", self.env())
        self.assertEqual(self.env()["DATABASE_URL"], "postgresql://opendmt3@db:5432/opendmt3")
        ran = [" ".join(cmd) for cmd in self.ran]
        self.assertTrue(any("rm --stop --force game site admin" in c for c in ran))
        up = [cmd for cmd in self.ran if "up" in cmd and "never" in cmd][-1]
        self.assertEqual(self.files(up), [os.path.join(ROOT, "compose.yaml"), beside])

    def split(self, *words):
        """./dmt3 layout split with the one process running: (its words on standard error, its exit code)."""
        err = io.StringIO()
        with mock.patch.object(dmt3, "is_running", return_value=True), contextlib.redirect_stderr(err):
            try:
                code = dmt3.main(["layout", "split"] + list(words))
            except SystemExit as e:
                code = e.code
        return " ".join(err.getvalue().split()), code

    def test_a_split_again_goes_on_with_the_database_the_data_is_in(self):
        # REPO-123: apart on a MariaDB, one process again, apart again without naming it. Before, the second made a
        # PostgreSQL on MariaDB's volume, which never started, and undoing it left the one process without its database.
        self.healthy("db", "server", "game", "site", "admin")
        self.assertEqual(self.split("--database", "mariadb"), ("", 0))
        first = self.env()
        self.assertEqual(dmt3.main(["layout", "one"]), 0)
        said, code = self.split("--database", "postgresql")
        self.assertIn("the server's data is in MariaDB beside it already, and PostgreSQL would start empty", said)
        self.assertEqual((code, self.env()["DATABASE_BESIDE"]), (1, "mariadb"))
        self.assertEqual(self.split(), ("", 0))
        self.assertEqual(self.env(), first)
        # Each kind's data in a volume of its own.
        for kind in dmt3.BESIDE:
            with open(dmt3.BESIDE[kind][0], encoding="utf-8") as f:
                self.assertIn("\nvolumes:\n  %s:\n" % kind, f.read())
        # The one the Server tab moved the data to: followed, nothing made beside it, .env naming none.
        dmt3.main(["layout", "one"])
        os.remove(dmt3.ENV_FILE)
        self.answers["/data/database.json"] = (0, '{"kind": "postgresql", "address": "postgresql://dj@db.lan/odt3"}\n')
        del self.ran[:]
        self.assertEqual(self.split(), ("", 0))
        self.assertEqual({k for k in self.env() if k.startswith("DATABASE")}, set())
        self.assertFalse([cmd for cmd in self.ran if cmd[-1] in ("db", "--switch-only")])

    def test_a_first_step_that_fails_leaves_nothing_the_next_try_trips_over(self):
        # REPO-124: the database's container does not come up: its volume, made here with a password .env forgets, goes
        # too. Before, the volume stayed with the first password and every later try was refused its own.
        self.healthy("server")
        self.answers["up -d --no-build --pull missing db"] = (1, "Error: no space left on device\n")
        said, code = self.split()
        self.assertIn("step 1 did not finish: PostgreSQL did not start. The server runs as before, one process.", said)
        self.assertEqual(self.env(), {})
        self.assertIn(["docker", "volume", "rm", "opendmt3_postgresql"], self.ran)
        # One that was there before this command is never taken: with its password in .env it is used again, and
        # without it said before anything is touched.
        self.answers["docker volume ls"] = (0, "opendmt3_data\nopendmt3_postgresql\n")
        del self.ran[:]
        said, code = self.split()
        self.assertIn("a PostgreSQL from before is still on Docker (the volume opendmt3_postgresql)", said)
        self.assertFalse([cmd for cmd in self.ran if "up" in cmd or "rm" in cmd])
        dmt3.write_env({"DB_PASSWORD": "kept"})
        self.split()
        self.assertEqual(self.env(), {"DB_PASSWORD": "kept"})
        self.assertNotIn(["docker", "volume", "rm", "opendmt3_postgresql"], self.ran)

    def test_a_stop_on_the_way_is_put_back_like_a_step_that_fails(self):
        # REPO-125: Ctrl-C (or the terminal closed) in the data's move. Before, a traceback with the server stopped and
        # .env half written. The record in the data folder says where the data is by then.
        self.healthy("db", "server")
        recorded = []

        def stopped(cmd, capture=False, stdin=None):
            if "--switch-only" in cmd:
                # What the move had recorded by then, when it had.
                self.answers.update({"/data/database.json": (0, text) for text in recorded})
                # The move's own container, left by the command that was stopped, beside another command's.
                self.answers["docker ps -aq"] = (0, "1f2e3d\n0ther\n")
                raise KeyboardInterrupt
            return self.fake_run(cmd, capture)
        self.answers["docker ps -aq"] = (0, "0ther\n")
        at = {"kind": "sqlite", "address": "/data/openDMT3.sqlite"}
        self.answers["/data/database.json"] = (0, "Container made\n%s\n" % __import__("json").dumps(at))
        with mock.patch.object(dmt3, "run", stopped):
            said, code = self.split()
        self.assertEqual((code, self.env()), (1, {}))
        self.assertIn("step 2 did not finish: it was stopped. The server runs as before, one process.", said)
        ran = [" ".join(cmd) for cmd in self.ran]
        ran = ran[ran.index("docker rm -f 1f2e3d"):]
        order = [next(i for i, c in enumerate(ran) if part in c) for part in
                 ("docker rm -f 1f2e3d", "cat /data/database.json", "rm --stop --force db",
                  "volume rm opendmt3_postgresql", "up -d --no-build --pull never server")]
        self.assertEqual(order, sorted(order))
        self.assertFalse(dmt3.PUTTING_BACK)
        # Stopped just after the data moved: the one process starts on the database it is in now, which stays.
        at = {"kind": "postgresql", "address": "postgresql://opendmt3@db:5432/opendmt3 (password set)"}
        recorded.append(__import__("json").dumps(at) + "\n")
        del self.ran[:]
        with mock.patch.object(dmt3, "run", stopped):
            said, code = self.split("--database", "postgresql")
        self.assertIn("The data is in the database server by now, and the server runs on it as one process.", said)
        self.assertEqual(self.env()["DATABASE_URL"], "postgresql://opendmt3@db:5432/opendmt3")
        self.assertNotIn("LAYOUT", self.env())
        self.assertFalse([cmd for cmd in self.ran if cmd[:3] == ["docker", "volume", "rm"]])
        # Started with its database (no service named: both).
        self.assertEqual([cmd for cmd in self.ran if "never" in cmd][-1][-1], "never")

    def test_a_volume_the_data_may_be_in_is_never_taken(self):
        # REPO-136: the switch said it moved the data, then no container can be made any more (a full disk): neither the
        # services nor the look at the data folder's record. Before, a record that could not be read was taken for one
        # that says the data did not move, and the volume it had moved to was deleted.
        self.healthy("db", "server")
        for stopped, starts, now in ((False, False, "The one process did not come up again"),
                                     (True, False, "The one process did not come up again"),
                                     (True, True, "Where the data is could not be read: the server runs as one process "
                                                  "on the database server, which its start moves the data to")):
            full = []

            def docker(cmd, capture=False, stdin=None):
                words = " ".join(cmd)
                if "--switch-only" in words:
                    full.append(1)
                    if stopped:
                        raise KeyboardInterrupt
                elif full and ("/data/database.json" in words or " up " in words and not starts):
                    return 1, "Error response from daemon: no space left on device\n"
                return self.fake_run(cmd, capture)
            with self.subTest(stopped=stopped, starts=starts), mock.patch.object(dmt3, "run", docker):
                del self.ran[:]
                said, code = self.split("--database", "postgresql")
                self.assertEqual(code, 1)
                self.assertIn(now, said)
                self.assertFalse([cmd for cmd in self.ran if cmd[:3] == ["docker", "volume", "rm"] or
                                  cmd[-4:] == ["rm", "--stop", "--force", "db"]])
                # One process, on the database the data is in, or its next start moves it to: the password stays.
                env = self.env()
                self.assertEqual((env.get("LAYOUT"), env["DATABASE_URL"]), (None, dmt3.BESIDE["postgresql"][1]))
                self.assertRegex(env["DB_PASSWORD"], r"^[0-9a-f]{32}$")
            os.remove(dmt3.ENV_FILE)
        # One that cannot be read before anything is touched ends there.
        self.answers = {"/data/database.json": (1, "no space left on device\n")}
        del self.ran[:]
        said, code = self.split()
        self.assertIn("the server's data folder could not be read", said)
        self.assertFalse([cmd for cmd in self.ran if "up" in cmd or "stop" in cmd])

    def test_a_wrong_password_for_the_database_in_use_leaves_the_right_one(self):
        # REPO-137: the server serves from the owner's database already: the switch has nothing to move, and signs in.
        # Before, the three services failed on the password, and it was kept for the one process too, which never
        # started again.
        wrote = "DATABASE_URL=postgresql://dj@db.lan/odt3\nDB_PASSWORD=\"right\\$one\"  # the server's\n"
        with open(dmt3.ENV_FILE, "w", encoding="utf-8") as f:
            f.write(wrote)
        self.healthy("server")
        self.answers["/data/database.json"] = (0, '{"kind": "postgresql", "address": "postgresql://dj@db.lan:5432/odt3 '
                                                  '(password set)"}\n')
        self.answers["--switch-only"] = (2, "refused: the database refused the account or its password\n")
        with mock.patch.dict(os.environ, {"OPENDMT3_DB_PASSWORD": "wrong"}):
            said, code = self.split("--database", "postgresql://dj@db.lan/odt3")
        self.assertEqual(code, 1)
        self.assertIn("step 2 did not finish: the database refused the account or its password. The server runs as "
                      "before, one process.", said)
        with open(dmt3.ENV_FILE, encoding="utf-8") as f:
            self.assertEqual(f.read(), wrote)
        self.assertFalse([cmd for cmd in self.ran if cmd[-4:] == ["--force"] + list(dmt3.SPLIT_SERVICES)])

    def test_a_volume_made_by_hand_is_the_servers_too(self):
        # REPO-143: a server moved to another PC, its volumes made with docker volume create and filled, so without
        # Compose's label, and .env without the database's lines. Before, a split that did not finish took the players'
        # volume for one it had made and deleted it.
        here = ["opendmt3_data", "opendmt3_mariadb", "opendmt3_postgresql", "other_data"]

        def docker(cmd, capture=False, stdin=None):
            if cmd[:3] == ["docker", "volume", "rm"]:
                for name in cmd[3:]:
                    here.remove(name)
            if cmd[:3] == ["docker", "volume", "ls"]:
                return 0, "" if "--filter" in cmd else "\n".join(here) + "\n"
            return self.fake_run(cmd, capture)
        with mock.patch.object(dmt3, "run", docker):
            said, code = self.split()
            self.assertIn("a PostgreSQL from before is still on Docker (the volume opendmt3_postgresql)", said)
            # With its password, refused at the move: it stays.
            self.healthy("db", "server")
            dmt3.write_env({"DB_PASSWORD": "another"})
            self.answers["--switch-only"] = (2, "refused: the database refused the account or its password\n")
            said, code = self.split("--database", "postgresql")
            self.assertEqual((code, "The server runs as before" in said, len(here)), (1, True, 4))
            # And removed with the data, as the ones Compose made: no other server's.
            with mock.patch.object(dmt3, "last_backup_out", return_value=None):
                self.assertEqual(dmt3.cmd_remove(args_of("remove", "--delete-data", "--yes")), 0)
        self.assertEqual(here, ["other_data"])

    def test_a_split_of_a_server_without_data_says_none_has_moved(self):
        # REPO-144: no start has served from the data folder, so the switch has nothing to move; the three do not come
        # up. Before, the data was said to be in the database server by now, and .env kept the address that failed.
        with open(dmt3.ENV_FILE, "w", encoding="utf-8") as f:
            f.write("GAME_PORT=4725\n")
        self.healthy("server")
        self.answers["--switch-only"] = (0, "no data here yet: nothing to move into postgresql://dj@db.lan:5432/odt3\n")
        with mock.patch.object(dmt3, "wait_healthy", lambda names, seconds: list(names) == ["server"]):
            said, code = self.split("--database", "postgresql://dj@db.lan/odt3")
        self.assertEqual(code, 1)
        self.assertIn("did not come up apart. The server runs as before, one process.", said)
        with open(dmt3.ENV_FILE, encoding="utf-8") as f:
            self.assertEqual(f.read(), "GAME_PORT=4725\n")
        # A server that was stopped, the game service started on the new database before the admin's port was found
        # taken: its record is there by now, and so the server is, without a word of data; its database does not stay up
        # beside the stopped server.
        self.healthy("db")

        def started(names, seconds):
            self.answers["/data/database.json"] = (0, '{"kind": "postgresql", "address": "postgresql://opendmt3@db:5432/'
                                                      'opendmt3 (password set)"}\n')
            return list(names) == ["db"]
        self.answers["--switch-only"] = (0, "no data here yet: nothing to move into postgresql://opendmt3@db:5432/"
                                            "opendmt3\n")
        err = io.StringIO()
        with mock.patch.object(dmt3, "wait_healthy", started), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit):
            dmt3.main(["layout", "split"])
        self.assertIn("did not come up apart. The server is on the database server by now, as one process (stopped, as it "
                      "was).", " ".join(err.getvalue().split()))
        self.assertEqual(self.env()["DATABASE_URL"], "postgresql://opendmt3@db:5432/opendmt3")
        self.assertEqual(self.ran[-1][-4:], ["rm", "--stop", "--force", "db"])
        self.assertFalse([cmd for cmd in self.ran if cmd[:3] == ["docker", "volume", "rm"]])

    def test_a_split_that_fails_gives_env_back_to_the_byte(self):
        # REPO-135: whatever its owner wrote in it and however. Before, a password with a quote ended the putting back in
        # a traceback that said it, the server stopped.
        for wrote in ("DB_PASSWORD=\"it's\"\n\n# mine\nGAME_PORT=4725\n", "DATABASE_URL='mysql://dj@db.lan/o'\n"
                      "DB_PASSWORD=\"it's\" # theirs\n"):
            with open(dmt3.ENV_FILE, "w", encoding="utf-8", newline="") as f:
                f.write(wrote)
            self.healthy("db", "server")
            self.answers["--switch-only"] = (2, "refused: not moved\n")
            said, code = self.split("--database", "postgresql")
            self.assertEqual((code, "it's" in said), (1, False))
            self.assertIn("The server runs as before, one process.", said)
            with open(dmt3.ENV_FILE, encoding="utf-8", newline="") as f:
                self.assertEqual(f.read(), wrote)

    def test_one_process_again_takes_the_three_alone(self):
        # REPO-138: a database the owner started beside the server by hand (packaging/docker/postgres.yaml's head) is in
        # none of the files ./dmt3 reads: before, going back to one process took its container away (--remove-orphans).
        dmt3.write_env({"LAYOUT": "split", "DATABASE_URL": "postgresql://opendmt3@db:5432/opendmt3", "DB_PASSWORD": "p"})
        self.healthy("server")
        self.assertEqual(dmt3.main(["layout", "one"]), 0)
        self.assertNotIn("--remove-orphans", sum(self.ran, []))
        # The same database, a split that does not come up: it stays, as the one process goes on with it.
        self.answers["docker ps -q"] = (0, "0db\n")
        self.answers["--switch-only"] = (2, "refused: made-up\n")
        del self.ran[:]
        self.healthy("db", "server")
        said, code = self.split("--database", "postgresql")
        self.assertEqual((code, "The server runs as before" in said), (1, True))
        self.assertFalse([cmd for cmd in self.ran if cmd[-4:] == ["rm", "--stop", "--force", "db"]])
        del self.answers["docker ps -q"], self.answers["--switch-only"]
        # Stopped while the three go: they go all the same, before the one process starts on their ports.
        dmt3.write_env({"LAYOUT": "split"})
        gone = []

        def stopped(cmd, capture=False, stdin=None):
            if cmd[-5:-3] == ["--stop", "--force"] and not gone:
                gone.append(1)
                raise KeyboardInterrupt
            return self.fake_run(cmd, capture)
        del self.ran[:]
        err = io.StringIO()
        with mock.patch.object(dmt3, "run", stopped), contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            dmt3.main(["layout", "one"])
        self.assertIn("the server starts as one process", " ".join(err.getvalue().split()))
        ran = [" ".join(cmd) for cmd in self.ran]
        order = [next(i for i, c in enumerate(ran) if part in c) for part in (
            "rm --stop --force game site admin", "up -d --no-build --pull never")]
        self.assertEqual(order, sorted(order))

    def test_a_volume_the_players_are_in_is_not_offered_for_deletion(self):
        # REPO-140: .env lost its lines, the players are in the database beside the server: its volume is the only copy.
        self.answers["docker volume ls"] = (0, "opendmt3_data\nopendmt3_postgresql\n")
        self.answers["/data/database.json"] = (0, '{"kind": "postgresql", "address": "postgresql://opendmt3@db:5432/'
                                                  'opendmt3 (password set)"}\n')
        said, code = self.split()
        self.assertIn("the server's players and plays are in the PostgreSQL beside it (the volume opendmt3_postgresql)",
                      said)
        self.assertIn("put DB_PASSWORD back in .env", said)
        self.assertNotIn("docker volume rm", said)
        self.assertFalse([cmd for cmd in self.ran if "up" in cmd or "rm" in cmd[:-1] and "--rm" not in cmd])

    @unittest.skipIf(os.name == "nt", "no SIGHUP there")
    def test_a_terminal_that_says_twice_it_is_closed_still_has_things_put_back(self):
        # REPO-139: the shell tells what it runs, then the system does when the shell is gone. Before, one that came
        # between the steps and their putting back ended the command there, the server left half way.
        import signal
        import subprocess
        import sys
        import time
        code = ("import importlib.machinery, importlib.util, sys, time\n"
                "loader = importlib.machinery.SourceFileLoader('dmt3', %r)\n"
                "dmt3 = importlib.util.module_from_spec(importlib.util.spec_from_loader('dmt3', loader))\n"
                "loader.exec_module(dmt3)\n"
                "def steps(*given):\n"
                "    open(sys.argv[1] + '-began', 'w').close()\n"
                "    time.sleep(60)\n"
                "def undone(*given):\n"
                "    with dmt3.putting_back():\n"
                "        time.sleep(0.3)\n"
                "        open(sys.argv[1], 'w').close()\n"
                "dmt3.ENV_FILE = sys.argv[2]\n"
                "dmt3.refuse_old_image = lambda image: 0\n"
                "dmt3.served_from = lambda: (True, None)\n"
                "dmt3.volumes = lambda name=None: []\n"
                "dmt3.is_running = lambda: True\n"
                "dmt3.run = lambda *given, **more: (0, '')\n"
                "dmt3.split_steps, dmt3.split_undone = steps, undone\n"
                "dmt3.layout_split('postgresql')\n" % os.path.join(ROOT, "dmt3"))
        for attempt in range(3):
            done = os.path.join(self.folder, "put-back-%d" % attempt)
            child = subprocess.Popen([sys.executable, "-c", code, done, dmt3.ENV_FILE], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL))
            until = time.monotonic() + 30
            while not os.path.exists(done + "-began") and time.monotonic() < until:
                time.sleep(0.01)
            # As fast as they can be said, from another process, for a tenth of a second.
            until = time.monotonic() + 0.1
            while time.monotonic() < until:
                child.send_signal(signal.SIGHUP)
            child.wait(timeout=60)
            self.assertTrue(os.path.exists(done), "ended by %s" % child.returncode)

    @unittest.skipIf(os.name == "nt", "no SIGHUP there")
    def test_a_closed_terminal_stops_a_move_as_ctrl_c_does(self):
        # REPO-125: in a process of its own, whose terminal's going away (SIGHUP) it must outlive to put things back.
        import subprocess
        import sys
        code = ("import importlib.machinery, importlib.util, os, signal, sys\n"
                "loader = importlib.machinery.SourceFileLoader('dmt3', %r)\n"
                "dmt3 = importlib.util.module_from_spec(importlib.util.spec_from_loader('dmt3', loader))\n"
                "loader.exec_module(dmt3)\n"
                "try:\n"
                "    with dmt3.stops_heard():\n"
                "        os.kill(os.getpid(), signal.SIGHUP)\n"
                "except KeyboardInterrupt:\n"
                "    with dmt3.putting_back():\n"
                "        os.kill(os.getpid(), signal.SIGHUP)\n"
                "        os.kill(os.getpid(), signal.SIGINT)\n"
                "        print('to nowhere')\n"
                "        dmt3.run(['true'])\n"
                "    open(sys.argv[1], 'w').close()\n" % os.path.join(ROOT, "dmt3"))
        done = os.path.join(self.folder, "put-back")
        ended = subprocess.run([sys.executable, "-c", code, done], capture_output=True, text=True, timeout=60)
        self.assertEqual((ended.returncode, ended.stdout), (0, ""), ended.stderr)
        self.assertTrue(os.path.exists(done))

    def test_services_that_do_not_come_up_say_why_before_they_go(self):
        # REPO-126: their own last lines, read before their containers are taken away. Before, "./dmt3 logs says why"
        # pointed to containers that were gone.
        self.healthy("db", "server", "game", "admin")
        self.answers["/data/database.json"] = (0, '{"kind": "sqlite", "address": "/data/openDMT3.sqlite"}\n')
        self.answers["logs --no-log-prefix --tail 12 site"] = (0, "refused: the site's port 4730 is taken\n")
        real = dmt3.wait_healthy
        # The waits' own clock, a minute and a half a look.
        clock = iter(range(0, 100000, 90))
        with mock.patch.object(dmt3, "wait_healthy", lambda services, seconds, files=(): real(
                services, seconds, clock=lambda: next(clock), nap=lambda s: None, files=files)):
            said, code = self.split("--database", "postgresql")
        self.assertEqual(code, 1)
        self.assertIn("step 4 did not finish: site did not come up apart. The data is in the database server by now", said)
        self.assertIn("    | refused: the site's port 4730 is taken", self.said)
        ran = [" ".join(cmd) for cmd in self.ran]
        logs, gone = (next(i for i, c in enumerate(ran) if part in c) for part in (
            "logs --no-log-prefix", "rm --stop --force game site admin"))
        self.assertLess(logs, gone)

    def test_a_password_env_cannot_keep_is_refused_before_anything_is_touched(self):
        # REPO-127: a quote in the owner's database's password: one line, not a traceback with .env half written.
        with mock.patch.dict(os.environ, {"OPENDMT3_DB_PASSWORD": "it's"}):
            said, code = self.split("--database", "postgresql://dj@db.lan/odt3")
        self.assertIn("has a ' or a line break in it, which .env cannot keep", said)
        self.assertEqual((code, self.env()), (1, {}))
        self.assertNotIn("it's", said)

    @unittest.skipIf(os.name == "nt", "Windows has no such rights")
    def test_an_env_with_a_password_is_its_owners_from_the_moment_it_is_made(self):
        # REPO-128
        made = []
        real = os.open

        def opened(path, flags, mode=0o777, **more):
            made.append(mode)
            return real(path, flags, mode, **more)
        with mock.patch.object(dmt3.os, "open", opened):
            dmt3.write_env({"DB_PASSWORD": "made-up"})
        self.assertEqual((made, os.stat(dmt3.ENV_FILE).st_mode & 0o777), ([0o600], 0o600))
        with open(dmt3.ENV_FILE, encoding="utf-8") as f:
            self.assertIn("# The database's password: this file is its owner's alone.\n", f.read())

    def test_a_stopped_server_s_database_is_started_for_its_data_s_commands(self):
        # REPO-129: after ./dmt3 down, with the database beside the server: started, waited for, stopped again. Before,
        # the backup, the setup and the removal with the data failed on a database that was not there.
        dmt3.write_env({"LAYOUT": "split", "DATABASE_BESIDE": "postgresql", "DB_PASSWORD": "made-up",
                        "DATABASE_URL": "postgresql://opendmt3@db:5432/opendmt3"})
        self.images.add(dmt3.published_image())
        started = []

        def running(cmd, capture=False, stdin=None):
            words = " ".join(cmd)
            if words.endswith("up -d --no-build --pull never db"):
                started.append(1)
                self.healthy("db")
            elif words.endswith("rm --stop --force db"):
                del started[:]
                self.healthy()
            if "--backup" in words or "--count-accounts" in words:
                self.assertTrue(started, "its database is not up")
            return self.fake_run(cmd, capture)
        self.healthy()
        with mock.patch.object(dmt3, "run", running):
            self.assertEqual(dmt3.main(["backup"]), 0)
            # PostgreSQL's image is not on this PC: got first.
            self.assertIn(["docker", "pull", "postgres:17"], self.ran)
            self.assertEqual(started, [])
            self.assertEqual(dmt3.main(["setup", "--no-start", "--address", "192.0.2.5"]), 0)
            self.assertEqual(started, [])
            with mock.patch.object(dmt3, "last_backup_out", side_effect=lambda: self.assertTrue(started) or "/b"):
                self.assertEqual(dmt3.main(["remove", "--delete-data", "--yes"]), 0)
        # Apart, no edge.yaml: its server service has no image there, and Compose refused the removal.
        down = next(cmd for cmd in self.ran if "down" in cmd)
        self.assertEqual(self.files(down), [os.path.join(ROOT, "compose.split.yaml"), dmt3.BESIDE["postgresql"][0]])
        self.assertIn("The server and its data are removed", " ".join(self.said))

    def test_a_database_started_for_a_command_goes_whatever_ends_it(self):
        # REPO-141: Ctrl-C while it is waited for, a setup's step that fails, the wizard left while it looks: gone again.
        # Never under a server started on it meanwhile. Before, the first three left it running.
        dmt3.write_env({"LAYOUT": "split", "DATABASE_BESIDE": "postgresql", "DB_PASSWORD": "made-up",
                        "DATABASE_URL": "postgresql://opendmt3@db:5432/opendmt3"})
        self.images.add(dmt3.published_image())
        self.healthy()

        def last():
            return [" ".join(cmd[-4:]) for cmd in self.ran if cmd[-1] == "db"][-1]
        gone, made = "rm --stop --force db", "--no-build --pull never db"
        with mock.patch.object(dmt3, "wait_healthy", side_effect=KeyboardInterrupt), self.assertRaises(
                KeyboardInterrupt), dmt3.database_beside(False):
            self.fail("not waited for")
        self.assertEqual(last(), gone)
        # Asked to end while the command runs: the same. Before, this process ended there and the container stayed.
        self.addCleanup(signal.signal, signal.SIGTERM, signal.signal(signal.SIGTERM, lambda number, frame: self.fail(
            "ended at once")))
        for command in (lambda: dmt3.main(["backup"]), lambda: dmt3.main(["setup", "--no-start", "--address", "192.0.2.5"])):
            del self.ran[:]
            self.healthy()
            with mock.patch.object(dmt3, "wait_healthy", lambda names, seconds: signal.raise_signal(signal.SIGTERM)), \
                    self.assertRaises(KeyboardInterrupt):
                command()
            self.assertEqual(last(), gone)
        # Stopped while its own container works, which Compose lists as the server's, running: that container goes first.
        # Before, it was taken for the server, and the database stayed up.
        import json
        own = json.dumps({"Service": "admin", "State": "running", "Health": "", "Labels":
                          "com.docker.compose.oneoff=True,com.docker.compose.service=admin"})
        self.healthy()

        def works(cmd, capture=False, stdin=None):
            if "--backup" in cmd:
                self.answers.update({"ps --all --format json": (0, own), "docker ps -aq": (0, "0wn\n")})
                raise KeyboardInterrupt
            if cmd[:3] == ["docker", "rm", "-f"]:
                self.answers["docker ps -aq"] = (0, "")
            return self.fake_run(cmd, capture)
        with mock.patch.object(dmt3, "wait_healthy", return_value=True), mock.patch.object(dmt3, "run", works), \
                self.assertRaises(KeyboardInterrupt):
            dmt3.main(["backup"])
        self.assertIn(["docker", "rm", "-f", "0wn"], self.ran)
        self.assertEqual(last(), gone)
        # Another command's container that works with that database by then: it stays.
        self.healthy()
        del self.ran[:]
        with mock.patch.object(dmt3, "wait_healthy", return_value=True), dmt3.database_beside(False):
            self.answers["docker ps -q"] = (0, "0ther\n")
        self.assertEqual(last(), made)
        # A setup whose step fails, and one whose accounts cannot be counted.
        for step in ("mkdir", "--count-accounts"):
            del self.ran[:]
            self.answers = {step: (1, "made-up failure\n")}
            self.healthy()
            with mock.patch.object(dmt3, "wait_healthy", return_value=True), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                dmt3.main(["setup", "--no-start", "--address", "192.0.2.5"])
            self.assertEqual(last(), gone, step)
        # The server started by another hand while the command ran: its database stays.
        self.answers = {}
        self.healthy()
        del self.ran[:]
        with mock.patch.object(dmt3, "wait_healthy", return_value=True), dmt3.database_beside(False):
            self.healthy("db", "game", "site", "admin")
        self.assertEqual(last(), made)
        # The wizard left while its look waits for the database, on a thread of its own.
        import threading
        self.healthy()
        del self.ran[:]
        waits, left = threading.Event(), threading.Event()

        def wait(services, seconds, files=()):
            waits.set()
            return left.wait(20)
        door = dmt3.FrontDoor()
        with mock.patch.object(dmt3, "wait_healthy", wait):
            look = threading.Thread(target=door.accounts)
            look.start()
            self.assertTrue(waits.wait(20))
            door.close()
            self.assertEqual(last(), gone)
            left.set()
            look.join(20)
        # Left before its container was made: none is.
        door = dmt3.FrontDoor()
        door.close()
        del self.ran[:]
        self.assertIsNone(door.accounts())
        self.assertFalse([cmd for cmd in self.ran if "up" in cmd])

    def test_the_wizard_starts_the_stopped_servers_database_without_a_word_and_takes_it_away(self):
        # REPO-132: the wizard's look at a stopped server's accounts, its page on the screen: the database beside the
        # server started, nothing printed over the page; left without a setup, the database goes again; one that cannot
        # be started leaves the count for later (before, the wizard ended there).
        dmt3.write_env({"LAYOUT": "split", "DATABASE_BESIDE": "postgresql", "DB_PASSWORD": "made-up",
                        "DATABASE_URL": "postgresql://opendmt3@db:5432/opendmt3"})
        self.images.add(dmt3.published_image())
        self.answers["--count-accounts"] = (0, "3\n")
        self.healthy()
        door, err = dmt3.FrontDoor(), io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(dmt3, "wait_healthy", return_value=True):
            self.assertEqual(door.accounts(), 3)
        self.assertIn("up -d --no-build --pull never db", " ".join(self.ran[-2]))
        self.healthy("db")
        door.close()
        self.assertTrue(" ".join(self.ran[-1]).endswith("rm --stop --force db"))
        # Set up and running by now: its database stays.
        self.healthy("db", "admin")
        del self.ran[:]
        door.close()
        self.assertFalse([cmd for cmd in self.ran if "rm" in cmd])
        self.healthy()
        door = dmt3.FrontDoor()
        with contextlib.redirect_stderr(err), mock.patch.object(dmt3, "wait_healthy", return_value=False):
            self.assertIsNone(door.accounts())
        self.assertEqual((self.said, err.getvalue()), ([], ""))

    def test_up_gets_the_images_of_what_runs_beside_the_server(self):
        # REPO-130: the database's and the cache's, as Caddy's: every start says --pull never. One that cannot be pulled
        # says the file to load it from.
        dmt3.write_env({"LAYOUT": "split", "DATABASE_BESIDE": "mariadb", "DATABASE_URL": dmt3.BESIDE["mariadb"][1],
                        "CACHE_BESIDE": "valkey"})
        self.images.add(dmt3.published_image())
        self.assertEqual(dmt3.main(["up"]), 0)
        pulled = [cmd[2] for cmd in self.ran if cmd[:2] == ["docker", "pull"]]
        self.assertEqual([name.split(":")[0] for name in pulled], ["mariadb", "valkey/valkey"])
        self.images -= set(pulled)
        self.answers["docker pull"] = (1, "")
        with mock.patch.object(dmt3, "run", lambda cmd, capture=False, stdin=None: (1, "") if cmd[:2] == [
                "docker", "pull"] else self.fake_run(cmd, capture)):
            self.assertEqual(dmt3.main(["up"]), 1)
        self.assertIn("docker load -i mariadb.tar (docs/closed-network.md)", " ".join(self.said))
        # The closed network's guide saves each under that name, at the release its file names.
        with open(os.path.join(ROOT, "docs", "closed-network.md"), encoding="utf-8") as f:
            guide = f.read()
        for kind in dmt3.BESIDE:
            self.assertIn("`%s` into `%s.tar`" % (dmt3.image_in(dmt3.BESIDE[kind][0]), kind), " ".join(guide.split()))

    def test_a_move_that_fails_puts_the_one_process_back_as_it_was(self):
        dmt3.write_env({"SITE_ADDRESS": "http://192.0.2.5:4730/"})
        self.healthy("db", "server")
        self.answers["--switch-only"] = (2, "refused: not moved to postgresql://opendmt3@db:5432/opendmt3: that "
                                            "database holds data\n")
        err = io.StringIO()
        with mock.patch.object(dmt3, "is_running", return_value=True), self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(err):
            dmt3.main(["layout", "split"])
        # .env as it was, the database container made here gone, the one process started again, said in one line.
        self.assertEqual(self.env(), {"SITE_ADDRESS": "http://192.0.2.5:4730/"})
        ran = [" ".join(cmd) for cmd in self.ran]
        self.assertTrue(any("rm --stop --force db" in c for c in ran))
        self.assertTrue([c for c in ran if "up -d" in c][-1].endswith("up -d --no-build --pull never server"))
        # Wrapped in a terminal's 80 columns under its name.
        self.assertEqual(err.getvalue(), "dmt3: step 2 did not finish: not moved to\n"
                                         "      postgresql://opendmt3@db:5432/opendmt3: that database holds data. The\n"
                                         "      server runs as before, one process.\n")

    def test_layout_alone_says_how_they_run_and_the_way_to_the_other(self):
        self.healthy("server")
        self.assertEqual(dmt3.main(["layout"]), 0)
        self.assertEqual(self.said[0], "Layout: one process (game, site and admin in one container)")
        self.assertIn("  server  running (healthy)", self.said)
        self.assertEqual(self.said[-1], "Apart: ./dmt3 layout split (a PostgreSQL beside them, or --database URL)")


class CacheCommandTest(RecordedDocker):
    """CACHE-17: ./dmt3 cache. cache on starts a Valkey beside the server (packaging/docker/valkey.yaml), its password
    made and handed to Compose and the check by name alone; the server's own --cache-check passes before anything is
    kept; then .env keeps it (its owner's alone), every command takes the cache's file, and the running services start
    again told of it, the running server's check made again. A check that does not pass takes the Valkey away and
    leaves .env and the server as they were; cache off takes it away; cache alone says how it is. With either layout."""

    # The server's own check of a cache that passes, as --cache-check prints it (and its log's line, left out).
    PASSED = ("Checking the cache at redis://cache:6379/0 (password set)\n  ok    Answers at its address\n"
              "  ok    Signs in\n  ok    Its release: Valkey 8.1.12\n  ok    Writes, reads and deletes its keys\n"
              "  ok    Passes events on\nThe cache passed every check.\n"
              "2026-12-01 12:00:00,000 INFO the cache at redis://cache:6379/0 answers again\n")

    # Compose's answer to ps, and a command's -f files, as LayoutTest has them.
    healthy, files = LayoutTest.healthy, LayoutTest.files

    def cache_on(self):
        self.healthy("server", "game", "site", "admin", "cache", "db")
        self.answers["--cache-check"] = (0, self.PASSED)
        with mock.patch.object(dmt3, "is_running", return_value=True):
            self.assertEqual(dmt3.main(["cache", "on"]), 0)

    def test_on_checks_it_before_it_keeps_it_and_off_takes_it_away(self):
        valkey = os.path.join(ROOT, "packaging", "docker", "valkey.yaml")
        self.cache_on()
        env = self.env()
        self.assertEqual((env["CACHE_BESIDE"], env["CACHE_URL"]), ("valkey", "redis://cache:6379/0"))
        self.assertRegex(env["CACHE_PASSWORD"], r"^[0-9a-f]{32}$")
        if os.name != "nt":
            self.assertEqual(os.stat(dmt3.ENV_FILE).st_mode & 0o777, 0o600)
        # The password on no command line: Compose and the check's container take it from the environment by name.
        self.assertFalse([cmd for cmd in self.ran if env["CACHE_PASSWORD"] in " ".join(cmd)])
        ran = [" ".join(cmd) for cmd in self.ran]
        # The Valkey first, then the check in a container of the server's image beside it, then the services again,
        # then the running server's own check.
        order = [next(i for i, c in enumerate(ran) if part in c) for part in
                 ("up -d --no-build --pull missing cache", "-e OPENDMT3_CACHE_PASSWORD server --cache-check "
                  "redis://cache:6379/0", "up -d --no-build --pull never", "exec -T server python -m opendmt3.server "
                  "--data /data --cache-check")]
        self.assertEqual(order, sorted(order))
        started = next(cmd for cmd in self.ran if "missing" in cmd)
        self.assertEqual(self.files(started), [os.path.join(ROOT, "compose.yaml"), valkey])
        up = next(cmd for cmd in self.ran if cmd[-4:] == ["-d", "--no-build", "--pull", "never"])
        self.assertEqual(self.files(up), [os.path.join(ROOT, "compose.yaml"), valkey])
        # Its health asked with its file named (Compose lists a service of a file it is given alone).
        first = self.ran.index(started)
        asked = next(cmd for cmd in self.ran[first:] if "ps" in cmd)
        self.assertIn(valkey, self.files(asked))
        # The check's own lines under its step, its log's line left out.
        self.assertIn("      ok    Its release: Valkey 8.1.12", self.said)
        self.assertIn("    The cache passed every check.", self.said)
        self.assertFalse([line for line in self.said if "INFO" in line])
        # One process: what the cache is worth to it said (none of its lists go there; none is the fastest).
        self.assertTrue(self.said[-3].startswith("Ready: the server has it"))
        self.assertEqual(self.said[-2:], ["One process keeps its own lists: a cache adds nothing, none is the fastest.",
                                          "Off again: ./dmt3 cache off"])
        # Every command now takes the cache's file; cache alone says it is there.
        self.assertIn(valkey, self.files(dmt3.compose("ps")))
        del self.said[:]
        with mock.patch.object(dmt3, "is_running", return_value=True):
            self.assertEqual(dmt3.main(["cache"]), 0)
        self.assertEqual(self.said[:3], ["Cache: Valkey beside the server (packaging/docker/valkey.yaml)",
                                         "  cache   running (healthy)", dmt3.ONE_PROCESS_CACHE])
        self.assertIn("  ok    Its release: Valkey 8.1.12", self.said)
        self.assertEqual(self.said[-1], "Off: ./dmt3 cache off (the server reads from its database alone)")
        # Off: the services again without it, then the Valkey gone; .env without its lines.
        del self.ran[:], self.said[:]
        with mock.patch.object(dmt3, "is_running", return_value=True):
            self.assertEqual(dmt3.main(["cache", "off"]), 0)
        self.assertFalse({"CACHE_BESIDE", "CACHE_URL", "CACHE_PASSWORD"} & set(self.env()))
        ran = [" ".join(cmd) for cmd in self.ran]
        up, gone = (next(i for i, c in enumerate(ran) if part in c) for part in ("up -d --no-build --pull never",
                                                                                 "rm --stop --force cache"))
        self.assertLess(up, gone)
        self.assertNotIn(valkey, self.files(self.ran[up]))
        self.assertIn(valkey, self.files(self.ran[gone]))
        self.assertEqual(self.said[-1], "On again: ./dmt3 cache on")
        self.assertNotIn(valkey, self.files(dmt3.compose("ps")))

    def test_a_check_that_does_not_pass_leaves_the_server_as_it_was(self):
        dmt3.write_env({"SITE_ADDRESS": "http://192.0.2.5:4730/"})
        self.healthy("server", "cache")
        self.answers["--cache-check"] = (1, "Checking the cache at redis://cache:6379/0 (password set)\n"
                                            "  ok    Answers at its address\n"
                                            "  FAIL  Signs in: The user or the password is wrong, or the user is off. "
                                            "Check both.\n"
                                            "refused: Signs in: The user or the password is wrong, or the user is "
                                            "off. Check both.\n")
        err = io.StringIO()
        with mock.patch.object(dmt3, "is_running", return_value=True), self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(err):
            dmt3.main(["cache", "on"])
        # .env as it was, the Valkey made here gone, the server never started again, said in one line.
        self.assertEqual(self.env(), {"SITE_ADDRESS": "http://192.0.2.5:4730/"})
        ran = [" ".join(cmd) for cmd in self.ran]
        self.assertTrue(ran[-1].endswith("rm --stop --force cache"))
        self.assertFalse([c for c in ran if c.endswith("up -d --no-build --pull never")])
        # Its row under the step, wrapped under its words in a terminal's 80 columns.
        self.assertIn("      FAIL  Signs in: The user or the password is wrong, or the user is off.\n"
                      "            Check both.", self.said)
        self.assertTrue(all(len(line) <= 80 for said in self.said for line in said.splitlines()))
        self.assertEqual(err.getvalue(), "dmt3: step 2 did not finish: Signs in: The user or the password is wrong, "
                                         "or the\n      user is off. Check both. The server runs as before, without a "
                                         "cache.\n")

    def test_a_server_without_the_check_is_refused_with_its_next_step(self):
        # An older server image (no --cache-check): its whole usage never runs under the step, and the refusal says
        # why with its one next step (this version's image); the server as it was.
        self.healthy("server", "cache")
        usage = ("Container odt3-server-run-1 Creating\nusage: __main__.py [-h] " +
                 " ".join("[--option-%d X]" % n for n in range(40)) +
                 "\n__main__.py: error: unrecognized arguments: --cache-check redis://cache:6379/0\n")
        self.answers["--cache-check"] = (2, usage)
        err = io.StringIO()
        with mock.patch.object(dmt3, "is_running", return_value=True), self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(err):
            dmt3.main(["cache", "on"])
        self.assertFalse([line for line in self.said if "--option-30" in line])
        self.assertEqual(err.getvalue(), "dmt3: step 2 did not finish: the server's image has no cache check, an older\n"
                                         "      one: ./dmt3 image gets this version's, then ./dmt3 cache on. The server\n"
                                         "      runs as before, without a cache.\n")
        self.assertNotIn("CACHE_BESIDE", self.env())
        # Another failure's last lines within a terminal's 80 columns, each under its bar.
        del self.said[:]
        self.answers["--cache-check"] = (2, "Container odt3-server-run-1 Creating\n" + "x" * 30 + " " +
                                            "y" * 70 + "\nTraceback (most recent call last): a made-up failure\n")
        with mock.patch.object(dmt3, "is_running", return_value=True), self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            dmt3.main(["cache", "on"])
        tail = [line for said in self.said for line in said.splitlines() if line.startswith("    |")]
        self.assertTrue(tail and all(len(line) <= 80 for line in tail), tail)

    def test_apart_the_three_take_it_and_a_stopped_server_takes_it_at_its_start(self):
        split, valkey = os.path.join(ROOT, "compose.split.yaml"), os.path.join(ROOT, "packaging", "docker",
                                                                               "valkey.yaml")
        beside = os.path.join(ROOT, "packaging", "docker", "postgres.yaml")
        dmt3.write_env({"LAYOUT": "split", "DATABASE_BESIDE": "postgresql",
                        "DATABASE_URL": "postgresql://opendmt3@db:5432/opendmt3", "DB_PASSWORD": "f" * 32})
        self.cache_on()
        # The check in the admin service (the data's commands' own), the three started again with it.
        check = next(cmd for cmd in self.ran if "redis://cache:6379/0" in cmd)
        self.assertEqual(check[check.index("--cache-check") - 1], "admin")
        up = next(cmd for cmd in self.ran if cmd[-4:] == ["-d", "--no-build", "--pull", "never"])
        self.assertEqual(self.files(up), [split, beside, valkey])
        self.assertIn("3/3 Server: told of it, game, site and admin started again", self.said)
        # Apart, the services share it (one process's words never said).
        self.assertTrue([line for line in self.said if line.startswith("Ready: the server's services share it")])
        self.assertNotIn(dmt3.ONE_PROCESS_CACHE, self.said)
        # cache alone apart: what it is worth with one process a service, as the Server tab's Cache row says it.
        del self.said[:]
        with mock.patch.object(dmt3, "is_running", return_value=True):
            self.assertEqual(dmt3.main(["cache"]), 0)
        self.assertEqual(self.said[2:4], ["Each service in one process: the site keeps its own lists, none is the "
                                          "fastest.",
                                          "A cache pays after the site restarts, or with several processes of a "
                                          "service."])
        self.assertNotIn(dmt3.ONE_PROCESS_CACHE, self.said)
        self.assertTrue(all(len(line) <= 80 for line in self.said))
        # The layout's move keeps it: one process again with the cache's file.
        self.assertEqual(self.files(dmt3.compose("up"))[-1], valkey)
        # A stopped server: the Valkey checked and kept, the server left stopped, its next start takes it.
        dmt3.write_env({"CACHE_BESIDE": None, "CACHE_URL": None, "CACHE_PASSWORD": None, "LAYOUT": None})
        del self.ran[:], self.said[:]
        self.answers["--cache-check"] = (0, self.PASSED)
        self.assertEqual(dmt3.main(["cache", "on"]), 0)
        self.assertEqual(self.env()["CACHE_BESIDE"], "valkey")
        self.assertFalse([cmd for cmd in self.ran if cmd[-4:] == ["-d", "--no-build", "--pull", "never"]
                          or "exec" in cmd])
        self.assertIn("3/3 Server: stopped, as it was; its next start takes the cache (./dmt3 up)", self.said)
        self.assertEqual(self.said[-2:], [dmt3.ONE_PROCESS_CACHE, "Off again: ./dmt3 cache off"])

    def test_alone_without_one_it_says_the_way_to_one(self):
        self.healthy("server")
        self.answers["--cache-check"] = (2, "refused: no cache is set (OPENDMT3_CACHE, or the admin's Server tab "
                                            "names one)\n")
        with mock.patch.object(dmt3, "is_running", return_value=True):
            self.assertEqual(dmt3.main(["cache"]), 0)
        self.assertEqual(self.said, ["Cache: none beside the server",
                                     "One process keeps its own lists: a cache adds nothing, none is the fastest.",
                                     "The server has no cache: it reads everything from its database.",
                                     "On: ./dmt3 cache on (a Valkey beside the server, its password kept in .env)"])
        # Within a terminal's 80 columns, as every ./dmt3 command's words.
        self.assertTrue(all(len(line) <= 80 for line in self.said))


if __name__ == "__main__":
    unittest.main()
