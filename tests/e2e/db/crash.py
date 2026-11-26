"""The game's results while the database is away and the game server is killed (tests/e2e/db/crash.sh drives it).

  python tests/e2e/db/crash.py send DATA URL FIRST LAST INTERVAL     results FIRST..LAST, one every INTERVAL seconds
  python tests/e2e/db/crash.py count DATA URL LAST                   what the database kept of results 1..LAST

`send` keeps each result through the game server's own path (server.GameServer.keep_results with its spool, as a
cabinet's 0x6E is kept), the spool replayed between two results as the server's replay task does, and appends each
result's number to DATA/sent.txt once keep_results returned (kept, or in the spool: both promise it is not lost). Each
result is one stage whose score is its number, so the database's plays say which were kept, and how many times. A
second `send` on the same DATA (after a kill) takes the spool the first left. At the end it replays until the spool is
empty (the database back), two minutes at most.

`count` prints the numbers: sent, kept once, kept twice or more, lost, and what the spool still holds; exit 1 unless
every result sent was kept exactly once and the spool is empty.
"""

import os
import sys
import time

sys.path.insert(0, os.getcwd())

from opendmt3.server import db, server as srv  # noqa: E402
from opendmt3.server.db import config as dbconfig  # noqa: E402
from opendmt3.server.services import accounts as acc, activity as act, records as rec, spool as sp  # noqa: E402

PLAYER = "CRASH"
# Short for the run: a result the database does not take within 2 s goes to the spool (the server's is 10 s).
srv.SPOOL_PATIENCE = 2.0


def stage(number):
    return {"song": 1 + number % 50, "pattern": 1, "score": number, "counts": [0] * 7, "raw": bytes(47)}


def open_game(data, url):
    database = db.open_database(dbconfig.parse(url), made_by="crash")
    connection = database.connect("game")
    accounts = acc.Accounts(connection)
    if accounts.by_login(PLAYER) is None:
        accounts.create(PLAYER, "pass1234", "CRASH")
    held = sp.Spool(sp.path_for(data))
    game = srv.GameServer(accounts=accounts, records=rec.Records(connection), activity=act.Activity(connection),
                          spool=held)
    return database, connection, held, game


def replay(held, game):
    """The spool written back while the database takes it (the replay task's one round); quiet while it is away."""
    try:
        if held.counts()["waiting"]:
            held.replay(game._replay_one)
    except Exception as e:  # noqa: BLE001 - the database away again: the next round tries
        print("replay: %s" % e, flush=True)


def send(data, url, first, last, interval):
    # Its process number, for the run's kill of exactly this process (never by a name or a pattern).
    with open(os.path.join(data, "pid"), "w") as f:
        f.write(str(os.getpid()))
    while True:
        try:
            database, connection, held, game = open_game(data, url)
            break
        except Exception as e:  # noqa: BLE001 - the database away at the start: asked again
            print("open: %s" % e, flush=True)
            time.sleep(1)
    with open(os.path.join(data, "sent.txt"), "a") as sent:
        for number in range(first, last + 1):
            replay(held, game)
            # Started: a kill from here to its end leaves it in flight (it may be kept, never twice).
            sent.write("%d start\n" % number)
            sent.flush()
            os.fsync(sent.fileno())
            try:
                row, _ = game.keep_results(PLAYER, "198.51.100.9", None, 0, [stage(number)], 0)
            except Exception as e:  # noqa: BLE001 - neither kept nor spooled: not counted as sent
                print("result %d: %s" % (number, e), flush=True)
                continue
            sent.write("%d %s\n" % (number, "spooled" if row == srv.SPOOLED else "kept"))
            sent.flush()
            os.fsync(sent.fileno())
            time.sleep(interval)
    end = time.monotonic() + 120
    while held.counts()["waiting"] and time.monotonic() < end:
        replay(held, game)
        time.sleep(1)
    print("send %d..%d done, %d waiting in the spool" % (first, last, held.counts()["waiting"]), flush=True)
    held.close()
    connection.close()
    database.close()


def count(data, url, last):
    with open(os.path.join(data, "sent.txt")) as f:
        lines = [line.split() for line in f if line.strip()]
    # Sent: keep_results returned (kept, or in the spool); in flight: started when its sender was killed.
    sent = {int(n) for n, how in lines if how != "start"}
    flight = {int(n) for n, how in lines if how == "start"} - sent
    spooled = sum(1 for _, how in lines if how == "spooled")
    database = db.open_database(dbconfig.parse(url), made_by="crash")
    connection = database.connect("site")
    try:
        kept = {}
        for (score,) in connection.execute("SELECT score FROM plays WHERE score BETWEEN 1 AND ?", (last,)):
            kept[score] = kept.get(score, 0) + 1
    finally:
        connection.close()
        database.close()
    held = sp.Spool(sp.path_for(data))
    waiting = held.counts()["waiting"]
    held.close()
    once = sum(1 for n in sent if kept.get(n) == 1)
    twice = sorted(n for n, times in kept.items() if times > 1)
    lost = sorted(n for n in sent if n not in kept)
    print("sent %d (%d through the spool), kept once %d, kept twice or more %d, lost %d, in flight at the kill %d "
          "(kept %d), still in the spool %d" % (len(sent), spooled, once, len(twice), len(lost), len(flight),
                                                sum(1 for n in flight if n in kept), waiting))
    if twice or lost:
        print("twice: %s; lost: %s" % (twice[:20], lost[:20]))
    return 0 if once == len(sent) and not twice and not lost and not waiting and spooled else 1


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "send":
        send(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), float(sys.argv[6]))
    elif mode == "count":
        sys.exit(count(sys.argv[2], sys.argv[3], int(sys.argv[4])))
    else:
        sys.exit("send or count")
