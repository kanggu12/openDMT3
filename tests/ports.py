"""Free TCP ports for the tests that start real servers: never one port twice in one process.

The system hands out a free port by binding port 0; a test then lets it go and starts its server there a moment
later. Asked twice in a row, the system may give the same port back (it is free again), and a test that takes a
game's, a site's and the admin pages' ports so would start two of its parts on one port: the second could not
listen. Every port handed out is kept for the rest of the process, so the next ask skips it; tests of one process
(the parallel runner runs many in one) never share one.

    from tests.ports import free_port
    port = free_port()
"""

import contextlib
import socket
import threading

# Every port this process has handed out, and the lock that keeps two threads from taking one.
_GIVEN = set()
_LOCK = threading.Lock()
# How many of the system's picks one ask tries before it says none is left.
TRIES = 200


def free_port(host="127.0.0.1"):
    """A TCP port nothing listens on now that this process has never handed out before."""
    with _LOCK:
        for _ in range(TRIES):
            with contextlib.closing(socket.socket()) as s:
                s.bind((host, 0))
                port = s.getsockname()[1]
            if port not in _GIVEN:
                # Kept for the process's life: the test that asked uses it now or never.
                _GIVEN.add(port)
                return port
    raise RuntimeError("no free port this process has not handed out already, in %d tries" % TRIES)
