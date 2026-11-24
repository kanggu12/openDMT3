"""TS-SET: every setting defined once and read from the command line, the environment, the data folder's files or its
default, in that order; a value the deployment gives fixed, a secret never read back out, a start setting's change
waiting for the next start."""

import json
import os
import shutil
import stat
import tempfile
import unittest

from opendmt3.server import settings as st


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.data)

    def made(self, argv=(), environ=None):
        return st.Settings(self.data, argv=argv, environ=environ or {})

    def test_the_command_line_wins_over_the_environment_over_the_file_over_the_default(self):
        # SET-01
        self.made().change({"game.port": 5001})
        self.assertEqual(self.made().value("game.port").source, "file")
        self.assertEqual(self.made().get("game.port"), 5001)
        env = {"OPENDMT3_GAME_PORT": "5002"}
        self.assertEqual((self.made(environ=env).get("game.port"), self.made(environ=env).value("game.port").source),
                         (5002, "environment"))
        for argv in (["--port", "5003"], ["--port=5003"]):
            found = self.made(argv=argv, environ=env).value("game.port")
            self.assertEqual((found.value, found.source, found.fixed_by), (5003, "command line", "--port"))
        self.assertEqual(st.Settings(tempfile.mkdtemp()).value("game.port").source, "default")
        self.assertIs(self.made(argv=["--metrics"]).get("metrics.enabled"), True)

    def test_what_the_deployment_gives_is_fixed_and_shown_with_where_it_is_set(self):
        made = self.made(environ={"OPENDMT3_WEB_PORT": "4800"})
        with self.assertRaises(st.SettingsError) as caught:
            made.change({"site.port": 4900})
        self.assertIn("OPENDMT3_WEB_PORT", str(caught.exception))
        shown = [v for v in made.view()["groups"]["listeners"] if v["key"] == "site.port"][0]
        self.assertEqual((shown["editable"], shown["fixed_by"], shown["value"]), (False, "OPENDMT3_WEB_PORT", 4800))
        with self.assertRaises(st.SettingsError):
            made.change({"server.data": "/elsewhere"})
        # Nothing of a refused change is kept, the other keys of it neither.
        with self.assertRaises(st.SettingsError):
            made.change({"game.port": 5005, "site.port": 4900})
        self.assertEqual(self.made().value("game.port").source, "default")

    def test_a_secret_is_never_read_back_out(self):
        # SET-02: the page, the API and the files of values never hold a secret; its own file is its owner's alone.
        made = self.made(environ={"OPENDMT3_DATABASE": "postgresql://u:Url-Secret-1@h/n"})
        made.change({"database.password": "Pw-Secret-2", "metrics.token": "Tok-Secret-3",
                     "site.webhook": "https://chat.example/hooks/Hook-Secret-4"})
        shown = json.dumps(self.made(environ={"OPENDMT3_DATABASE": "postgresql://u:Url-Secret-1@h/n"}).view())
        for secret in ("Url-Secret-1", "Pw-Secret-2", "Tok-Secret-3", "Hook-Secret-4"):
            self.assertNotIn(secret, shown)
        with open(os.path.join(self.data, st.FILE), encoding="utf-8") as f:
            values = f.read()
        self.assertNotIn("Secret", values)
        for name in (st.FILE, st.SECRETS):
            mode = stat.S_IMODE(os.stat(os.path.join(self.data, name)).st_mode)
            self.assertEqual(mode, 0o600, name)
        self.assertEqual(self.made().get("database.password"), "Pw-Secret-2")
        database = [v for v in self.made().view()["groups"]["database"] if v["key"] == "database.password"][0]
        self.assertEqual((database["set"], "value" in database), (True, False))

    def test_a_secrets_file_wins_over_its_variable(self):
        path = os.path.join(self.data, "pw")
        with open(path, "w", encoding="utf-8") as f:
            f.write("from-the-file\n")
        made = self.made(environ={"OPENDMT3_DB_PASSWORD": "plain", "OPENDMT3_DB_PASSWORD_FILE": path})
        found = made.value("database.password")
        self.assertEqual((found.value, found.fixed_by), ("from-the-file", "OPENDMT3_DB_PASSWORD_FILE"))
        with self.assertRaises(st.SettingsError) as caught:
            self.made(environ={"OPENDMT3_DB_PASSWORD_FILE": os.path.join(self.data, "none")}).get("database.password")
        self.assertIn("OPENDMT3_DB_PASSWORD_FILE", str(caught.exception))

    def test_a_start_settings_change_waits_for_the_next_start(self):
        # SET-03
        running = self.made()
        self.assertEqual(running.change({"database.pool": 20, "site.address": "http://192.0.2.7:4730/"}),
                         ["database.pool", "site.address"])
        view = running.view()
        pool = [v for v in view["groups"]["database"] if v["key"] == "database.pool"][0]
        self.assertEqual((pool["value"], pool["next_start"], view["restart"]), (10, 20, True))
        self.assertEqual(running.get("database.pool"), 10)
        # The next start runs with it.
        self.assertEqual((self.made().get("database.pool"), self.made().view()["restart"]), (20, False))

    def test_a_value_a_setting_refuses_is_said_in_words(self):
        made = self.made()
        for changes in ({"game.port": 70000}, {"database.tls": "always"}, {"metrics.enabled": "maybe"},
                        {"site.address": "ftp://x"}, {"no.such": 1}, {"database.host": "a\nb"}):
            with self.subTest(changes=changes), self.assertRaises(st.SettingsError):
                made.change(changes)

    def test_the_database_comes_from_the_address_or_the_fields(self):
        self.assertEqual(st.database_config(self.made()).kind, "sqlite")
        self.assertEqual(st.database_config(self.made()).path, os.path.join(os.path.abspath(self.data),
                                                                            "openDMT3.sqlite"))
        found = st.database_config(self.made(environ={"OPENDMT3_DATABASE": "mysql://u:in-url@h/n",
                                                      "OPENDMT3_DB_PASSWORD": "apart"}))
        self.assertEqual((found.kind, found.password), ("mysql", "apart"))
        self.made().change({"database.kind": "postgresql", "database.host": "db.example", "database.name": "odt3",
                            "database.user": "odt3", "database.password": "pw", "database.tls": "verify"})
        found = st.database_config(self.made())
        self.assertEqual((found.kind, found.host, found.port, found.tls, found.password),
                         ("postgresql", "db.example", 5432, "verify", "pw"))

    def test_the_servers_start_reads_the_file_where_the_command_line_and_the_environment_say_nothing(self):
        # SET-07: the server's arguments filled from the settings (server/__main__.py main()).
        from opendmt3.server import __main__ as server_cli
        self.made().change({"game.port": 5100, "site.address": "http://192.0.2.9:4730/"})
        args = server_cli.parser().parse_args(["--data", self.data])
        st.apply(args, self.made(argv=["--data", self.data]))
        self.assertEqual((args.port, args.site_address, args.web_port), (5100, "http://192.0.2.9:4730/", 4730))
        args = server_cli.parser().parse_args(["--data", self.data, "--port", "5200"])
        st.apply(args, self.made(argv=["--data", self.data, "--port", "5200"], environ={"OPENDMT3_WEB_PORT": "4800"}))
        self.assertEqual((args.port, args.web_port), (5200, 4800))

    def test_the_server_programs_copies_of_its_file_read_as_the_files(self):
        # The server program (opendmt3-server) gives its kept ports on the command line: the page may change them.
        from opendmt3.server import standalone
        standalone.keep(self.data, game_port=5300, site_address="http://192.0.2.10:4730/")
        made = standalone.run_settings(self.data)
        port = made.value("game.port")
        self.assertEqual((port.value, port.source, port.fixed_by), (5300, "file", None))
        self.assertEqual(made.value("site.address").source, "file")
        # What the program works out itself stays its own: every address for the game.
        self.assertEqual(made.value("game.host").fixed_by, "--host")
        made.change({"game.port": 5301})
        self.assertIn("5301", " ".join(standalone.server_args(self.data)))

    def test_a_key_is_defined_once(self):
        with self.assertRaises(ValueError):
            st.register(st.Setting("game.port", "int"))


if __name__ == "__main__":
    unittest.main()
