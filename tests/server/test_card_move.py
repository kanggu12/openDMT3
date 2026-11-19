"""Tests for a player's move to a new card (services/accounts.py move_card: the Platinum Crew service's card transfer):
the new number logs in, the old one never does again and is never dealt again, its tries at a cabinet are counted for
the admin, and the game refuses it as it refuses a banned card. Every player and number here is made up."""

import asyncio
import os
import random
import shutil
import tempfile
import time
import unittest
from unittest import mock

from opendmt3.server import db, messages
from opendmt3.server.server import GameServer
from opendmt3.server.services import accounts, records
# The game server's tests, by their module: a class named here would be found and run again in this file.
from tests.server import test_server as game


class MoveRulesTest(unittest.TestCase):
    """The rules of a move to a new card, on a database of their own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = db.connect(os.path.join(self.tmp, "server.sqlite"))
        self.addCleanup(self.db.close)
        self.accounts = accounts.Accounts(self.db)
        self.row = self.accounts.create("NOVA", "pass1234", "DJ NOVA")

    def test_a_move_deals_a_new_number_and_retires_the_old_one_by_its_hash(self):
        old = self.row["card"]
        # A new account's card dates from its making.
        self.assertEqual(self.row["card_since"], self.row["created_at"])
        ends = self.accounts.move_card("NOVA", "moved", who="NOVA", now=1762560300)
        row = self.accounts.by_login("NOVA")
        self.assertNotEqual(row["card"], old)
        self.assertEqual((ends, row["card_since"]), ((old[-4:], row["card"][-4:]), 1762560300))
        # The new number logs in; the old one is no account's, and kept by its hash alone.
        self.assertEqual(self.accounts.by_card(row["card"])["id"], self.row["id"])
        self.assertIsNone(self.accounts.by_card(old))
        dump = "\n".join(self.db.iterdump())
        self.assertNotIn(old, dump)
        self.assertIn(accounts.card_hash(old), dump)
        retired = self.accounts.retired_cards(self.row["id"])
        self.assertEqual([(r["card_end"], r["since"], r["retired_at"], r["why"], r["who"], r["tried"])
                          for r in retired], [(old[-4:], self.row["created_at"], 1762560300, "moved", "NOVA", 0)])
        # The change log names the ends only.
        line = self.db.execute("SELECT what FROM changes ORDER BY id DESC LIMIT 1").fetchone()[0]
        self.assertEqual(line, "moved NOVA to a new card: ...%s to ...%s" % ends)
        # The records, the DJ card and the points are the account's: nothing of them moves.
        self.assertEqual((row["id"], row["dj_name"], row["icon"], row["max_points"]),
                         (self.row["id"], "DJ NOVA", self.row["icon"], self.row["max_points"]))

    def test_a_retired_number_is_never_dealt_again(self):
        old = self.row["card"]
        self.accounts.move_card("NOVA", who="NOVA")
        # The dice give the retired number first, then a fresh one: the fresh one is dealt.
        fresh = "12345678901234567890"
        digits = iter(old + fresh)
        with mock.patch.object(accounts.secrets, "choice", lambda _: next(digits)):
            self.assertEqual(self.accounts.create("RIO", "pass1234", "RIO")["card"], fresh)

    def test_a_new_password_retires_the_card_too_and_twenty_are_kept(self):
        old = self.row["card"]
        self.accounts.set_password("NOVA", "pass5678", who="BOSS")
        retired = self.accounts.retired_cards(self.row["id"])
        self.assertEqual([(r["card_end"], r["why"], r["who"]) for r in retired], [(old[-4:], "password", "BOSS")])
        # An admin's moves (made later than now, so they are the newest): the newest twenty stay, the oldest go, the
        # new password's among them.
        later = int(time.time()) + 3600
        for n in range(25):
            self.accounts.move_card("NOVA", "admin", who="BOSS", now=later + n)
        retired = self.accounts.retired_cards(self.row["id"])
        self.assertEqual(len(retired), accounts.RETIRED_KEPT)
        self.assertEqual((retired[0]["retired_at"], retired[-1]["retired_at"]), (later + 24, later + 5))
        with self.assertRaises(ValueError):
            self.accounts.move_card("NOVA", "lost", who="BOSS")
        with self.assertRaises(accounts.AccountError):
            self.accounts.move_card("NOBODY", who="BOSS")

    def test_cards_retired_in_one_second_are_listed_by_their_own_order_and_the_earliest_go(self):
        # Moves in one second (an admin's, one after another): listed newest first by the order they were retired, each
        # row's own number (SQLite's row number ordered them before; no table of another database has one), and past
        # RETIRED_KEPT the earliest of them go.
        before = self.accounts.db.execute("SELECT COALESCE(MAX(id), 0) FROM cards_retired").fetchone()[0]
        same = int(time.time()) + 3600
        moves = accounts.RETIRED_KEPT + 2
        for _ in range(moves):
            self.accounts.move_card("NOVA", "admin", who="BOSS", now=same)
        kept = [tuple(r) for r in self.accounts.db.execute(
            "SELECT id, card_end FROM cards_retired WHERE account_id = ? ORDER BY id", (self.row["id"],))]
        self.assertEqual([number for number, _ in kept], list(range(before + 3, before + moves + 1)))
        listed = self.accounts.retired_cards(self.row["id"])
        self.assertEqual([r["card_end"] for r in listed], [end for _, end in reversed(kept)])

    def test_a_cabinets_try_of_a_retired_card_is_counted_and_an_unknown_card_is_not(self):
        old = self.row["card"]
        self.accounts.move_card("NOVA", who="NOVA")
        self.assertEqual(self.accounts.retired_try(old, "198.51.100.7:50000", now=1762560400), ("NOVA", old[-4:]))
        self.assertEqual(self.accounts.retired_try(old, "198.51.100.8:50000", now=1762560500), ("NOVA", old[-4:]))
        self.assertIsNone(self.accounts.retired_try("99999999999999999999", "198.51.100.7:50000"))
        row = self.accounts.retired_cards(self.row["id"])[0]
        self.assertEqual((row["tried"], row["tried_at"], row["tried_from"]), (2, 1762560500, "198.51.100.8:50000"))


class RetiredCardLoginTest(game.LoopTest):
    """The game's login with a card its player moved off: refused as a banned card is, the try counted."""

    # The card login's own setting up and steps (test_server.py), without its tests.
    card = game.CardLoginTest.card
    login_answer = game.CardLoginTest.login_answer
    asyncTearDown = game.CardLoginTest.asyncTearDown

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tmp = tempfile.mkdtemp()
        self.db = db.connect(os.path.join(self.tmp, "server.sqlite"))
        self.accounts = accounts.Accounts(self.db)
        self.row = self.accounts.create("NOVA", "pass1234", "DJ NOVA")
        self.server = await GameServer("127.0.0.1", 0, rng=random.Random(5), accounts=self.accounts,
                                       records=records.Records(self.db)).start()
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.port)
        self.client = game.StandInClient(reader, writer)
        await self.client.handshake()

    async def test_the_old_card_gets_the_failed_login_alone_and_the_new_one_logs_in(self):
        old = self.row["card"]
        self.accounts.move_card("NOVA", who="NOVA")
        with self.assertLogs("opendmt3.server", "WARNING") as said:
            await self.card(old)
            result = await self.client.read(9)
        # The result alone, as a banned card's: no records, no player, no first places; nobody logged in.
        self.assertEqual((result[0], result[8]), (0x64, messages.AUTH_FAILED))
        self.assertIsNone(next(iter(self.server.connections)).player)
        # The server's line names whose old card it was, by its end only.
        self.assertIn("a retired card of NOVA", "\n".join(said.output))
        self.assertIn("card ...%s" % old[-4:], "\n".join(said.output))
        self.assertNotIn(old, "\n".join(said.output))
        # The try is counted on the old card's row, from the cabinet's address.
        retired = self.accounts.retired_cards(self.row["id"])[0]
        self.assertEqual(retired["tried"], 1)
        self.assertTrue(retired["tried_from"].startswith("127.0.0.1"))
        # The new card logs the same player in.
        await self.card(self.accounts.by_login("NOVA")["card"])
        info = (await self.login_answer())["info"]
        self.assertEqual(info[20:38].decode("utf-16-le").rstrip("\0"), "DJ NOVA")


if __name__ == "__main__":
    unittest.main()
