"""One cell of tests/e2e/cache/run.sh's matrix: a cache at HOST:PORT tried as the server uses it, a line of JSON out.

    python tests/e2e/cache/cell.py check HOST PORT [--user U] [--password P] [--tls off|on|verify] [--ca FILE]
        the sheet's checks (services/cache.check), then the calls the server makes (a list kept, a limit's counter,
        an event published, this server's keys deleted alone) and two services sharing a list; ok when each answers
        as it should
    python tests/e2e/cache/cell.py away HOST PORT ...    the cache stopped: every call None within its wait, away
    python tests/e2e/cache/cell.py back HOST PORT ...    the cache started again: answering again past the pause

Run from the repository's top with a Python that has the server's libraries and redis-py."""

import argparse
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.getcwd())

from opendmt3.server import db  # noqa: E402
from opendmt3.server.services import cache, records  # noqa: E402
from opendmt3.server.web import cache as lists  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=("check", "away", "back"))
    p.add_argument("host")
    p.add_argument("port", type=int)
    p.add_argument("--user")
    p.add_argument("--password")
    p.add_argument("--tls", default="off")
    p.add_argument("--ca")
    a = p.parse_args()
    cadata = open(a.ca, encoding="ascii").read() if a.ca else None
    # The narrow user's cache at a numbered database, which asks for a right of its own (SELECT).
    config = cache.Config(a.host, a.port, 2 if a.user else 0, a.user, a.password, a.tls, cadata)
    prefix = "opendmt3:%d:" % os.getpid()
    out = {"what": a.what, "ok": False}
    if a.what == "check":
        found = cache.check(config, prefix)
        out.update(server=found.get("name"), version=found.get("version"),
                   checks=["%s:%s" % (r["key"], "ok" if r["ok"] else r["code"]) for r in found["rows"]])
        if not all(r["ok"] for r in found["rows"]) or len(found["rows"]) != len(cache.CHECKS):
            print(json.dumps(out))
            return 1
        running = cache.Cache(config, prefix)
        running.hello()
        calls = {
            "set": running.set("lists:x", b"[1]", 60) is True,
            "get": running.get("lists:x") == b"[1]",
            "incr": [running.incr("door:192.0.2.7", 60) for _ in range(2)] == [1, 2],
            "publish": running.publish("events", b"changed") is not None,
        }
        # Two services of a split's lists on this cache (records.share: only a split's share them): the second
        # reads the first's.
        made = []
        data = tempfile.mkdtemp()
        connection = db.connect(os.path.join(data, "openDMT3.sqlite"))
        records.share(True)
        try:
            first, second = lists.Lists(), lists.Lists()
            first.shared = second.shared = running
            value = {"rows": [(1, "NOVA", 990000)], "by_song": {56: [1]}}
            first.get(connection, ("rankings", 0), lambda: made.append(1) or value)
            calls["lists"] = second.get(connection, ("rankings", 0), lambda: made.append(1) or value) == value \
                and len(made) == 1
        finally:
            records.share(False)
            connection.close()
        calls["delete"] = (running.delete_all() or 0) >= 3
        out.update(server_seen=running.server, calls=calls, ok=all(calls.values()))
        running.close()
    else:
        running = cache.Cache(config, prefix)
        started = time.monotonic()
        answer = running.get("lists:x")
        took = time.monotonic() - started
        if a.what == "away":
            # Within its wait (and the connection's), None, away.
            out.update(seconds=round(took, 2), ok=answer is None and not running.up and took < 3)
        else:
            out.update(seconds=round(took, 2), ok=running.up and running.error is None)
        running.close()
    print(json.dumps(out))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
