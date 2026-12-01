"""SPLIT-01: what the pages know of the game server, read through services/presence.py (its links, when it started,
the messages it kept, whether it listens, its hold): in one process the game server in memory, each answer a copy; a
site without a game server reads none of it. On a made-up game server with the calls the real one has."""

import contextlib
import unittest

from opendmt3.server.services import presence


class MadeUpGame:
    """A game server's calls as the pages use them (GameServer.live, started, received, messages, listening, paused),
    with what it was given."""

    def __init__(self, links, received=(), listening=True):
        self._links = links
        self._received = list(received)
        self.messages = list(received)
        self.started = 1800000000.5
        self._listening = listening
        # How many times its hold was taken and given back.
        self.holds = []

    def live(self):
        return [dict(link) for link in self._links]

    def received(self):
        return list(self._received)

    def listening(self):
        return self._listening

    @contextlib.contextmanager
    def paused(self):
        self.holds.append("taken")
        try:
            yield
        finally:
            self.holds.append("given back")


class PresenceTest(unittest.TestCase):

    def test_the_game_server_of_this_process_is_read_in_memory_each_answer_a_copy(self):
        game = MadeUpGame([{"address": "192.0.2.7", "online": True, "player": "NOVA"},
                           {"address": "192.0.2.8", "online": False, "player": None}],
                          received=[{"at": 1.0, "name": "LOGIN"}, {"at": 2.0, "name": "PLAY"}])
        seen = presence.Local(game)
        self.assertTrue(seen.present)
        # Every link, and the cabinets connected as the Status page counts them (those that said who they are).
        self.assertEqual([link["address"] for link in seen.links()], ["192.0.2.7", "192.0.2.8"])
        self.assertEqual(seen.online(), 1)
        # A copy: what a page changes is not the game server's.
        seen.links()[0]["address"] = "changed"
        self.assertEqual(seen.links()[0]["address"], "192.0.2.7")
        self.assertEqual((seen.started(), seen.message_count()), (1800000000.5, 2))
        self.assertEqual([m["name"] for m in seen.received()], ["LOGIN", "PLAY"])
        self.assertIs(seen.listening(), True)
        # The hold a restore takes: the game server's own, given back after the block.
        with seen.held():
            self.assertEqual(game.holds, ["taken"])
        self.assertEqual(game.holds, ["taken", "given back"])

    def test_a_site_without_a_game_server_reads_none_of_it(self):
        seen = presence.Local(None)
        self.assertFalse(seen.present)
        self.assertEqual((seen.links(), seen.online(), seen.started(), seen.received(), seen.message_count(),
                          seen.listening()), ([], 0, None, [], 0, None))
        # Nothing to hold: the block runs as it is.
        with seen.held():
            pass

    def test_a_stand_in_that_cannot_say_it_listens_or_keeps_no_links_says_none(self):
        # A test's game server with fewer calls (no listening, no live): unknown, and no links.
        stand_in = type("StandIn", (), {"started": 0, "messages": []})()
        seen = presence.Local(stand_in)
        self.assertEqual((seen.listening(), seen.links(), seen.online()), (None, [], 0))

    def test_a_site_reads_its_own_presence_and_a_stand_in_site_one_of_its_game_server(self):
        game = MadeUpGame([{"address": "192.0.2.9", "online": True, "player": "RIO"}])
        # A site's own (Site.presence) is used as it is.
        own = presence.Local(game)
        site = type("Site", (), {"presence": own})()
        self.assertIs(presence.of(site), own)
        # A stand-in site with a game server alone: one is made of it.
        bare = type("Site", (), {"game_server": game})()
        self.assertEqual(presence.of(bare).online(), 1)
        # Neither: none.
        self.assertFalse(presence.of(object()).present)


if __name__ == "__main__":
    unittest.main()
