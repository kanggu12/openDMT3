"""TS-SET: every setting defined once and read from the command line, the environment, the data folder's files or its
default, in that order; a value the deployment gives fixed, a secret never read back out, a start setting's change
waiting for the next start."""

import contextlib
import io
import json
import logging
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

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
        # Both files their owner's alone: file modes are POSIX's (Windows keeps none to check).
        for name in (st.FILE, st.SECRETS) if os.name != "nt" else ():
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

    def test_an_empty_variable_leaves_a_secret_to_the_file_and_an_empty_secrets_file_is_given(self):
        # SPLIT-20: Compose hands an empty DB_PASSWORD for every unset one (compose.yaml, compose.split.yaml): the
        # password the page kept stays the one used (before, the empty variable was the deployment's password and the
        # database refused it); a secret's file, even empty, is the deployment's.
        self.made().change({"database.password": "kept-on-the-page"})
        found = self.made(environ={"OPENDMT3_DB_PASSWORD": ""}).value("database.password")
        self.assertEqual((found.value, found.source, found.fixed_by), ("kept-on-the-page", "file", None))
        path = os.path.join(self.data, "empty")
        with open(path, "w", encoding="utf-8") as f:
            f.write("")
        found = self.made(environ={"OPENDMT3_DB_PASSWORD_FILE": path}).value("database.password")
        self.assertEqual((found.value, found.fixed_by), ("", "OPENDMT3_DB_PASSWORD_FILE"))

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


class FirstReadTest(unittest.TestCase):
    """The data folder's files as a first start finds them, read alone and by the server's own start."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data)
        self.path = os.path.join(self.data, st.FILE)

    def write(self, raw):
        # The file's bytes as an editor or a cut-short copy left them.
        with open(self.path, "wb") as f:
            f.write(raw)

    def made(self, argv=(), environ=None):
        return st.Settings(self.data, argv=argv, environ=environ or {})

    def refused(self, made_with, **given):
        """The words a SettingsError says, from made_with(**given) and its check()."""
        with self.assertRaises(st.SettingsError) as caught:
            made_with(**given).check()
        return str(caught.exception)

    def start(self, *more):
        """The server's own start on the data folder (main(), as `python -m opendmt3.server`), up to serving
        (--setup-only; more: other flags in its place): its exit code, what it printed on its error output, and its
        log's lines."""
        from opendmt3.server import __main__ as server
        records = []
        handler = logging.Handler()
        # Every line the start logs, kept here alone (none reaches the run's own output).
        handler.emit = records.append
        logger = logging.getLogger("opendmt3.server")
        level, propagate = logger.level, logger.propagate
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        err = io.StringIO()
        try:
            # basicConfig left out: the test process's own logging stays as it is.
            with mock.patch("logging.basicConfig"), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                code = server.main(["--data", self.data] + (list(more) or ["--setup-only"]))
        finally:
            logger.removeHandler(handler)
            logger.setLevel(level)
            logger.propagate = propagate
        return code, err.getvalue(), [r.getMessage() for r in records]

    def test_none_empty_and_a_byte_order_mark_are_read_and_the_rest_refused_where_it_is_given(self):
        # SET-28
        self.assertEqual(self.made().value("game.port").source, "default")
        for raw in (b"", b"  \r\n"):
            # Nothing in it (an editor's empty save), only blanks: the defaults.
            self.write(raw)
            self.assertEqual(self.made().value("game.port").source, "default", raw)
        # Saved with a byte-order mark (Windows' Notepad did): read as written.
        self.write(b'\xef\xbb\xbf{"game_port": 5100}')
        self.assertEqual(self.made().get("game.port"), 5100)
        for raw, said in ((b'{"game_port": 51', " is not JSON ("), (b"[4725]", " is not a table of settings")):
            # Cut short, or not a table: refused, the file named with what to do, nothing taken from it.
            self.write(raw)
            with self.assertRaises(st.SettingsError) as caught:
                self.made()
            self.assertTrue(str(caught.exception).startswith(self.path + said), str(caught.exception))
            self.assertTrue(str(caught.exception).endswith(": put it right, or move it away to start with the "
                                                           "defaults"), str(caught.exception))
        # Keys no setting has (a typo, a later version's): listed, kept, the rest read.
        self.write(json.dumps({"game_port": 5100, "gmae_port": 1, "later.setting": "x"}).encode())
        made = self.made()
        made.check()
        self.assertEqual((made.get("game.port"), made.unknown()), (5100, ["gmae_port", "later.setting"]))
        # A value of the wrong kind: refused once read, named where it was given (the file with its own name of the
        # setting and what to do there; the variable; the flag).
        self.write(json.dumps({"game_port": "forty"}).encode())
        self.assertEqual(self.refused(self.made), "%s: game_port (game.port) is a whole number; put it right there, "
                                                  "or take it out for the default" % self.path)
        self.assertEqual(self.refused(self.made, environ={"OPENDMT3_GAME_PORT": "forty"}),
                         "OPENDMT3_GAME_PORT: game.port is a whole number")
        self.assertEqual(self.refused(self.made, argv=["--port", "forty"]), "--port: game.port is a whole number")
        # A secret's file variable naming no file: its own words name the variable and the file, once.
        none = os.path.join(self.data, "none")
        said = self.refused(self.made, environ={"OPENDMT3_DB_PASSWORD_FILE": none})
        self.assertTrue(said.startswith("OPENDMT3_DB_PASSWORD_FILE names %s, which cannot be read" % none), said)

    def test_the_servers_start_on_each_says_one_line_and_never_a_traceback(self):
        # SET-29: the server's own start (main()) up to serving.
        for raw in (None, b"", b'\xef\xbb\xbf{"game_port": 5100}'):
            if raw is not None:
                self.write(raw)
            code, err, logged = self.start()
            self.assertEqual((code, err), (0, ""), raw)
        self.write(json.dumps({"game_port": 5100, "gmae_port": 1}).encode())
        code, err, logged = self.start()
        self.assertEqual((code, err), (0, ""))
        # The key no setting has said once in the log, left in the file.
        self.assertEqual([line for line in logged if "gmae_port" in line],
                         ["settings.json holds gmae_port, which is no setting of this server: left as it is"])
        for raw, said in ((b'{"game_port": 51', "is not JSON"), (b"[4725]", "is not a table of settings"),
                          (json.dumps({"game_port": "forty"}).encode(), "game_port (game.port) is a whole number")):
            self.write(raw)
            code, err, _ = self.start()
            # Refused in one line naming the file, exit 2, never a traceback.
            self.assertEqual((code, len(err.strip().splitlines())), (2, 1), err)
            self.assertTrue(err.startswith("refused: %s" % self.path), err)
            self.assertIn(said, err)
            self.assertNotIn("Traceback", err)

    def test_a_data_folder_the_server_may_not_write_is_refused_in_one_line_with_the_next_step(self):
        # SET-30: the folder refused as a container's folder from the host owned by another user refuses it.
        import tempfile as temp
        from opendmt3.server.services import sources
        real_temporary, real_open = temp.TemporaryFile, os.open

        def temporary(*args, **kwargs):
            # The data folder itself refuses a new file; anywhere else as it is.
            if os.path.abspath(kwargs.get("dir") or "") == os.path.abspath(self.data):
                raise PermissionError(13, "Permission denied", self.data)
            return real_temporary(*args, **kwargs)
        for contained in (False, True):
            with mock.patch("tempfile.TemporaryFile", temporary), \
                    mock.patch.object(sources, "in_container", return_value=contained):
                code, err, _ = self.start()
            self.assertEqual((code, len(err.strip().splitlines())), (2, 1), err)
            self.assertTrue(err.startswith("refused: the data folder %s cannot be written (Permission denied): "
                                           % self.data), err)
            self.assertNotIn("Traceback", err)
            if contained and hasattr(os, "getuid"):
                # In a container: the user's numbers, and chown for the folder on the host.
                self.assertTrue(err.rstrip().endswith("chown -R %d:%d FOLDER" % (os.getuid(), os.getgid())), err)
            elif not contained:
                self.assertTrue(err.rstrip().endswith("or start the server with --data naming a folder that user may "
                                                      "write"), err)
            # Listing the backups only reads: not refused.
            with mock.patch("tempfile.TemporaryFile", temporary), \
                    mock.patch.object(sources, "in_container", return_value=contained):
                self.assertEqual(self.start("--backups")[:2], (0, ""))
        # The database's file there owned by another user (it would open read only and fail half way): named.
        database = os.path.join(self.data, "openDMT3.sqlite")
        open(database, "wb").close()

        def opening(path, flags, *args):
            if os.path.abspath(path) == os.path.abspath(database) and flags & os.O_WRONLY:
                raise PermissionError(13, "Permission denied", path)
            return real_open(path, flags, *args)
        with mock.patch("os.open", opening), mock.patch.object(sources, "in_container", return_value=False):
            code, err, _ = self.start()
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("refused: openDMT3.sqlite in the data folder %s cannot be written (Permission "
                                       "denied): " % self.data), err)
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            # A folder its user may not write, for real (a user's own runner; root writes anywhere, Windows has no
            # such mode).
            os.remove(database)
            os.chmod(self.data, 0o500)
            self.addCleanup(os.chmod, self.data, 0o700)
            code, err, _ = self.start()
            self.assertEqual(code, 2, err)
            self.assertTrue(err.startswith("refused: the data folder %s cannot be written" % self.data), err)


if __name__ == "__main__":
    unittest.main()
