"""What the site and the admin site know of the game server: its links (who is connected, who is logged in), when it
started, the messages it kept for the log page, whether it listens, and its hold while a restore or a reset rewrites
the database (STATE_AUDIT A4-A7).

The pages read the game server through this alone (tests/test_architecture.py refuses any other way from web/), so
that the services can run apart: in one process (`--role all`, the default) it is the game server of this process,
read in memory (Local); a site or an admin service of the split reads the game service's presence rows instead (the
roles' own reader, beside this one), and the pages stay as they are.
"""

import contextlib


def of(site):
    """The presence the pages read for `site`: its own (Site.presence), or one of its game server for a stand-in that
    has none (a test's site)."""
    found = getattr(site, "presence", None)
    return found if found is not None else Local(getattr(site, "game_server", None))


class Local:
    """The game server of this process, read in memory; `game` None for a site alone (no game server: no links, no
    start, nothing held). Each answer is a copy taken under the game server's own lock (GameServer.live, received):
    its loop goes on opening and closing links meanwhile."""

    def __init__(self, game):
        # The GameServer (or a test's stand-in with the same calls), or None.
        self._game = game

    @property
    def present(self):
        """Whether there is a game server to read (the site alone has none)."""
        return self._game is not None

    def links(self):
        """Every link now (GameServer.live: address, version, online, player, ...), a copy; none without a game
        server (or with a stand-in that keeps no links)."""
        if self._game is None or not hasattr(self._game, "live"):
            return []
        return list(self._game.live())

    def online(self):
        """How many links have said who they are (the cabinets connected, as the Status page counts them)."""
        return sum(1 for link in self.links() if link.get("online"))

    def started(self):
        """When the game server started (seconds since the epoch), or None without one."""
        return self._game.started if self._game is not None else None

    def received(self):
        """The messages the game server kept for the log page, oldest first (GameServer.received), a copy."""
        return list(self._game.received()) if self._game is not None else []

    def message_count(self):
        """How many messages the game server keeps now (the log page's count)."""
        return len(self._game.messages) if self._game is not None else 0

    def listening(self):
        """Whether the game server listens on its port now; None when that is not known (no game server, or one that
        cannot say)."""
        if self._game is None or not hasattr(self._game, "listening"):
            return None
        return bool(self._game.listening())

    def held(self):
        """The game server's reads and writes held for a `with` block (GameServer.paused: a restore or a reset rewrites
        the database under it), or nothing held without a game server."""
        return self._game.paused() if self._game is not None else contextlib.nullcontext()
