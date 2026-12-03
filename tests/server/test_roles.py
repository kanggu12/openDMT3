"""SPLIT-05 and SPLIT-06: the server's services run apart (--role). Each role opens its own listeners alone
(game: the cabinets' port; site: the players' site; admin: the admin site), and the start refuses in one line, with
its next step, what a split cannot run on: SQLite's file (one process's), or a data folder whose data is still in it
(three services would each copy it). On SQLite here for the listeners (the refusal is the command's, before serve);
the split on a database server is tests/e2e/split's."""

import asyncio
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

from opendmt3.server import __main__ as server_cli, settings as settings_mod, switch
from tests.ports import free_port
from tests.server.test_copy import seed


def listening(port):
    """Whether something answers on 127.0.0.1:`port` now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


class RoleTest(unittest.TestCase):

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)

    def settings(self, environ=None):
        return settings_mod.Settings(self.data, argv=(), environ=environ or {})

    def test_each_role_opens_its_own_listeners_alone(self):
        # SPLIT-05
        # The site's library: the site's roles need it.
        if importlib.util.find_spec("uvicorn") is None:
            self.skipTest("needs uvicorn")
        found = {}
        for role in ("game", "site", "admin"):
            game, web, admin = free_port(), free_port(), free_port()
            args = server_cli.parser().parse_args(["--data", self.data, "--port", str(game), "--web-port", str(web),
                                                   "--admin-port", str(admin), "--ops-port", "0", "--role", role])

            async def until(ports=(game, web, admin), role=role):
                # Up to 20 s for the role's listener, then what listens.
                for _ in range(400):
                    # A list, not a generator: an await inside a generator would make it an asynchronous one.
                    if any([await asyncio.to_thread(listening, port) for port in ports]):
                        break
                    await asyncio.sleep(0.05)
                await asyncio.sleep(0.2)
                found[role] = tuple([await asyncio.to_thread(listening, port) for port in ports])
            asyncio.run(server_cli.serve(args, self.data, until=until, settings=self.settings()))
        # (game, site, admin) listening for each role.
        self.assertEqual(found, {"game": (True, False, False), "site": (False, True, False),
                                 "admin": (False, False, True)})

    def test_a_split_on_sqlite_or_with_data_left_in_its_file_is_refused_with_its_next_step(self):
        # SPLIT-06
        self.assertIsNone(server_cli.split_refusal("all", self.data, self.settings()))
        said = server_cli.split_refusal("game", self.data, self.settings())
        self.assertIn("--role game runs one of the server's services apart from the others, which needs a database "
                      "server", said)
        self.assertIn("Run without --role, or name the database server", said)
        # A database server named, the data folder's SQLite file holding data: moved first, by one start without
        # --role.
        server = self.settings({"OPENDMT3_DATABASE": "postgresql://odt3@db.example:5432/odt3"})
        self.assertIsNone(server_cli.split_refusal("site", self.data, server))
        seed(switch.sqlite_file(self.data))
        said = server_cli.split_refusal("site", self.data, server)
        self.assertRegex(said, r"^this data folder's data \(\d+ rows\) is still in its SQLite file: start the server "
                               r"once without --role")

    def test_a_split_given_another_database_server_follows_the_data_and_refuses_an_empty_one(self):
        # SPLIT-32: each of the three opens the server the last run served from, however it is reached; another that
        # holds the data, saying so; an empty one is refused (before, all three started on it as a new server, and the
        # next start of one process was then at home there).
        from unittest import mock
        from opendmt3.server.db import config as dbconfig, copy as dbcopy
        switch.record(self.data, dbconfig.parse("postgresql://odt3@db.example:5432/odt3"))
        same = self.settings({"OPENDMT3_DATABASE": "postgresql://other@db.example/odt3?pool=20"})
        with mock.patch.object(dbcopy, "holds", side_effect=AssertionError("looked at")):
            opened, said = server_cli.split_database(self.data, same)
        self.assertEqual((opened.user, said, same.opened), ("other", None, opened))
        moved = self.settings({"OPENDMT3_DATABASE": "postgresql://odt3@new.example/odt3"})
        with mock.patch.object(dbcopy, "holds", return_value={"rows": 12}):
            opened, said = server_cli.split_database(self.data, moved)
        self.assertEqual(opened.host, "new.example")
        self.assertIn("which holds 12 rows", said)
        with mock.patch.object(dbcopy, "holds", lambda config: {"rows": 0 if config.host == "new.example" else 12}), \
                self.assertRaisesRegex(switch.SwitchError, "has none: set the database back"):
            server_cli.split_database(self.data, moved)

    def test_the_command_refuses_a_split_on_sqlite_in_one_line(self):
        # SPLIT-06: the server's own command, nothing served, no traceback.
        done = subprocess.run([sys.executable, "-m", "opendmt3.server", "--data", self.data, "--role", "site",
                               "--port", str(free_port()), "--web-port", str(free_port())],
                              capture_output=True, text=True, timeout=120,
                              env=dict(os.environ, PYTHONPATH=os.getcwd()))
        self.assertEqual(done.returncode, 2)
        self.assertIn("refused: --role site runs one of the server's services apart", done.stderr)
        self.assertNotIn("Traceback", done.stderr + done.stdout)

    def presence_rows(self):
        """The services' rows of presence in the data folder's SQLite file (none before its tables are made)."""
        import sqlite3
        connection = sqlite3.connect(switch.sqlite_file(self.data))
        try:
            return sorted(row[0] for row in connection.execute("SELECT service FROM service_presence"))
        except sqlite3.OperationalError:
            return []
        finally:
            connection.close()

    def test_a_split_services_row_of_presence_goes_at_its_stop(self):
        # SPLIT-17: the stop takes the row away while the database is open, so the other services' lamps go out at
        # once (before, the keeper was cancelled first and the row stayed until it aged out).
        if importlib.util.find_spec("uvicorn") is None:
            self.skipTest("needs uvicorn")
        seen = []

        async def until():
            # Up to 20 s for the service's first row, then the stop.
            for _ in range(400):
                found = await asyncio.to_thread(self.presence_rows)
                if found:
                    seen.append(found)
                    return
                await asyncio.sleep(0.05)
        for _ in range(5):
            args = server_cli.parser().parse_args(["--data", self.data, "--port", str(free_port()), "--web-port",
                                                   str(free_port()), "--admin-port", "0", "--ops-port", "0",
                                                   "--role", "site"])
            try:
                asyncio.run(server_cli.serve(args, self.data, until=until, settings=self.settings()))
                break
            except SystemExit as e:
                # Another process on this PC may take the port between the look and the start (tests run on
                # several processes at once): the listener then refuses at once (uvicorn ends the run), which is
                # not this test's case. Other ports are tried, as the standalone start's tests try them.
                if not isinstance(e.__context__, OSError) or e.__context__.errno not in (48, 98, 10048):
                    raise
                del seen[:]
        self.assertEqual(seen, [["site"]])
        self.assertEqual(self.presence_rows(), [])

    def test_one_service_keeps_the_machines_day_and_checks_the_providers(self):
        # SPLIT-31: a request to each site service of a split: the admin service alone starts the standing check (run
        # by two, a provider's one-time refresh token was used twice and the player refused) and the machine's points,
        # which count the game service's cabinets; the site service reads the day the admin service wrote.
        try:
            from starlette.testclient import TestClient
            from opendmt3.server.web.app import Site, create_app
        except ImportError:
            self.skipTest("needs the web libraries")
        from unittest import mock
        from opendmt3.server.services import machine, presence, records
        self.addCleanup(records.share, False)
        started, sites = [], {}
        # Each service a process of its own: no sampler shared through this one's.
        with mock.patch.object(machine.Sampler, "start", lambda sampler: started.append((role, "machine"))):
            for role in ("site", "admin", "all"):
                with mock.patch.object(machine, "_samplers", {}):
                    site = sites[role] = Site(self.data)
                if role != "all":
                    site.split(role)
                with mock.patch.object(site.standing, "start", lambda: started.append((role, "standing"))):
                    TestClient(create_app(site)).get("/login")
        # Asked at each request (a look at a flag once they run).
        self.assertEqual(sorted(set(started)), [("admin", "machine"), ("admin", "standing"), ("all", "machine"),
                                                ("all", "standing")])
        # The game service's row of presence says two cabinets: the admin service's points count them.
        connection = sites["admin"].connect()
        try:
            presence.write(connection, "game", "pod-a:1", 1, True, {"links": [{"online": True}, {"online": True}]})
        finally:
            connection.close()
        self.assertEqual(sites["site"].machine.figures()["points"], [])
        point = sites["admin"].machine.keep()
        self.assertEqual(point["cabinets"], 2)
        self.assertEqual(sites["site"].machine.figures()["points"], [point])
        sites["admin"].machine._busy = [40.0, 60.0]
        sites["admin"].machine.keep()
        self.assertEqual(len([p for p in sites["site"].machine.slots() if p]), 1)
        self.assertEqual(len(sites["site"].machine.figures()["points"]), 2)
        # How busy the processors were at the last point: this service measures none (before, none was said).
        self.assertEqual(sites["site"].machine.figures()["cpu"], 50.0)
        # A new point read by one request while another asks: the day as it was or as it is, never none.
        day, seen = sites["site"].machine, []
        before = os.stat(day.path)
        sites["admin"].machine.keep()
        # Written within one tick of the file system's clock (Windows' is some milliseconds long): still a new day.
        os.utime(day.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        real = day._kept

        def kept():
            with mock.patch.object(day, "_follow", lambda: None):
                seen.append(len(day.figures()["points"]))
            return real()
        with mock.patch.object(day, "_kept", kept):
            seen.append(len(day.figures()["points"]))
        self.assertEqual(seen, [2, 3])


if __name__ == "__main__":
    unittest.main()
