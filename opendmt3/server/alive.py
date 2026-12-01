"""Whether the server in this container is alive, for the image's HEALTHCHECK: `python -m opendmt3.server.alive` exits 0
when the operations port's /health/live answers (every service of a split has one: the game's has no site), else
when the site's /health does (a run without the operations port), and 1 when neither does. The ports from the
container's own environment (OPENDMT3_OPS_PORT, OPENDMT3_WEB_PORT), as the server reads them; the standard library
only."""

import os
import sys
import urllib.request

# Seconds each address is given to answer (the HEALTHCHECK's own limit is 5 for both).
WAIT = 2.0


def addresses(environ=None):
    """The addresses asked, in order: the operations port's liveness, then the site's health."""
    environ = os.environ if environ is None else environ
    return ["http://127.0.0.1:%s/health/live" % (environ.get("OPENDMT3_OPS_PORT") or 4729),
            "http://127.0.0.1:%s/health" % (environ.get("OPENDMT3_WEB_PORT") or 4730)]


def alive(environ=None, wait=WAIT):
    """True when one of the addresses answers 2xx."""
    for url in addresses(environ):
        try:
            with urllib.request.urlopen(url, timeout=wait) as answer:
                if 200 <= answer.status < 300:
                    return True
        except (OSError, ValueError):
            # Not listening, refused, too slow, or an answer that is no HTTP: the next one.
            continue
    return False


if __name__ == "__main__":
    sys.exit(0 if alive() else 1)
