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


@contextlib.contextmanager
def not_a_web_server(host="127.0.0.1"):
    """A port held by a program that answers, but not as a web server does: each connection gets a few bytes of
    something else and is closed. A client of the site's /health meets this when another program holds the site's
    port; http.client then raises an HTTPException (BadStatusLine), which is not an OSError.

        with not_a_web_server() as port:
            ...
    """
    listener = socket.socket()
    # Port 0: the system's free pick, held from now on (no other test can take it while this one runs).
    listener.bind((host, 0))
    listener.listen(8)
    # A short wait on accept, so the thread sees the end asked for without a connection to wake it.
    listener.settimeout(0.2)
    done = threading.Event()

    def answer():
        while not done.is_set():
            try:
                connection, _ = listener.accept()
            except (socket.timeout, OSError):
                continue
            with contextlib.closing(connection):
                connection.settimeout(2.0)
                with contextlib.suppress(OSError):
                    # The request read (or as much as came), then bytes no HTTP client takes for a status line.
                    connection.recv(4096)
                    connection.sendall(b"\x00\x01SSH-2.0-not-a-web-server\r\n\r\n")

    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    try:
        yield listener.getsockname()[1]
    finally:
        # The thread ends at its next turn; the listener closes after it, so no accept runs on a closed socket.
        done.set()
        thread.join(5)
        listener.close()
