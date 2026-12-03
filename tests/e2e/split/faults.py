"""The services apart under faults, with a light load (tests/e2e/split/faults.sh drives it).

  python tests/e2e/split/faults.py run OUT       the load and the probes, until OUT/stop is made (or an hour passes)
  python tests/e2e/split/faults.py judge OUT     each fault in OUT/events.txt against what the probes saw

`run` (in a container beside the three services, its addresses from the environment faults.sh gives it):

- a proxy in front of the cache (FAULTS_PROXY "PORT HOST:PORT"), which the services are told is the cache, holding back
  each of the cache's answers by the seconds /tmp/slow says (none, unless faults.sh writes a number there);
- once the three services are ready, CABINETS stand-in cabinets on the game service (tests/server/test_server.py's
  StandInClient): each keeps alive as the real client does, and every SESSION seconds a player's card login and three
  cleared stages under a score of its own, written down with the moment it was sent; a link that ends is made again a
  second later;
- a visitor signed in on the players' site asking for Home, the rankings and the songs in turn, every half second;
- the admin site's /health every second, each service's metrics (whether the cache answers: opendmt3_cache_up) every
  second, and the rows of presence in the database every second.

Every answer is a line of OUT/timeline.jsonl with its moment; at the end OUT/results.json says each result sent and
whether the database kept it.

`judge` reads OUT/events.txt (faults.sh's lines: MOMENT NAME start|end [WORDS]) and says, fault by fault, whether
each part did what it should: through the cache's faults every cabinet online, the site's and the admin's pages
answering and the site's cache said away then answering again; through a service's stop, the other two serving, its
row of presence gone at once and back, its pages or its cabinets back after its start; no result lost but those sent
while the game service stopped. Exit 0 when every check passes.
"""

import asyncio
import json
import os
import sys
import time

# Run from the repository root (python tests/e2e/split/faults.py), as the other e2e tools.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

# Seconds between one cabinet's sessions, and between its keep-alives (the real client's).
SESSION = 15.0
KEEP_ALIVE = 11.0
# The pages the visitor asks for in turn: each made from everyone's plays (the lists the cache shares).
PAGES = ("/", "/rankings", "/songs")
# Every made-up account's password (the cabinets' players and the visitor).
PASSWORD = "pass1234"
# The longest a run goes on without being told to stop (faults.sh's schedule takes about ten minutes).
LONGEST = 3600


class Timeline:
    """The probes' answers, a JSON line each with its moment, written as they come (a run cut short keeps them)."""

    def __init__(self, path):
        # Line-buffered: each answer on the disk at once.
        self.file = open(path, "a", buffering=1)

    def add(self, kind, **facts):
        # The wall clock: faults.sh's events are written by the same machine's clock.
        self.file.write(json.dumps(dict(t=time.time(), kind=kind, **facts)) + "\n")


class Proxy:
    """The cache's address as the services know it: each connection passed on to the real cache, every answer held
    back by the seconds the slow file says (read at most five times a second)."""

    def __init__(self, host, port, slow_file="/tmp/slow"):
        self.host, self.port, self.slow_file = host, port, slow_file
        # The delay now, and when the file was last read.
        self._delay, self._read_at = 0.0, 0.0

    def delay(self):
        now = time.monotonic()
        if now - self._read_at > 0.2:
            try:
                with open(self.slow_file) as f:
                    self._delay = float(f.read().strip() or 0)
            except (OSError, ValueError):
                # No file (or nothing readable in it): no delay.
                self._delay = 0.0
            self._read_at = now
        return self._delay

    async def pump(self, source, sink, slow):
        """Bytes from one side to the other until either ends; the cache's answers held back when `slow`."""
        try:
            while True:
                data = await source.read(65536)
                if not data:
                    break
                if slow and self.delay():
                    await asyncio.sleep(self.delay())
                sink.write(data)
                await sink.drain()
        except (OSError, ConnectionError, asyncio.IncompleteReadError):
            # Either side gone: the other is closed below, as a cache's own end would close it.
            pass
        finally:
            sink.close()

    async def handle(self, reader, writer):
        try:
            # The real cache: a stopped container's name is not found at once, a slow start waits 2 s at most.
            upstream_reader, upstream_writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 2)
        except (OSError, asyncio.TimeoutError):
            # No cache to pass it to: the connection ends, as a refused one would.
            writer.close()
            return
        await asyncio.gather(self.pump(reader, upstream_writer, False), self.pump(upstream_reader, writer, True))


class Cabinet:
    """One stand-in cabinet on the game service, linked again a second after its link ends."""

    def __init__(self, number, row, host, port, sent):
        self.number, self.row, self.host, self.port, self.sent = number, row, host, port, sent
        # Whether its link is up (the handshake answered and its notice sent), its sessions so far.
        self.online, self.sessions = False, 0
        # The card login's answer, and whether it let the player in.
        self.answered, self.login_ok = asyncio.Event(), False

    async def run(self, until):
        while time.time() < until:
            try:
                await self.link(until)
            except (OSError, ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                # The game service stopped, restarted or refused: linked again below.
                pass
            self.online = False
            await asyncio.sleep(1)

    async def link(self, until):
        from opendmt3.server import messages
        from tests.server.test_server import StandInClient
        reader, writer = await asyncio.wait_for(asyncio.open_connection(self.host, self.port), 3)
        client = StandInClient(reader, writer)
        reading = None
        try:
            answer = await client.handshake()
            if answer[8] != 1:
                raise ConnectionError("handshake refused")
            # The client's online notice, as the real one sends it after the handshake.
            notice = bytearray(8)
            notice[0] = 0x5E
            client.write(bytes(notice))
            self.online = True
            reading = asyncio.ensure_future(self.read_loop(client, messages))
            next_alive = time.time()
            # Sessions spread over the first period, as cabinets switched on one by one.
            next_session = time.time() + 2 + self.number % int(SESSION)
            while time.time() < until:
                if reading.done():
                    # The link ended while reading (EOF, a cut): its error ends this link.
                    reading.result()
                    raise ConnectionError("the link ended")
                now = time.time()
                if now >= next_alive:
                    keep = bytearray(8)
                    keep[0] = 0x0A
                    client.write(bytes(keep))
                    next_alive = now + KEEP_ALIVE
                if now >= next_session:
                    await self.session(client)
                    next_session = now + SESSION
                await writer.drain()
                await asyncio.sleep(0.2)
        finally:
            self.online = False
            if reading is not None:
                reading.cancel()
            writer.close()

    async def read_loop(self, client, messages):
        from tests.e2e.load.cabinets import read_any
        while True:
            msg = await read_any(client)
            if msg[0] == 0x06:
                # The server's ping: the real client answers 0x07.
                pong = bytearray(8)
                pong[0] = 0x07
                client.write(bytes(pong))
            elif msg[0] == 0x64:
                # The card login's result, after the player's records.
                self.login_ok = msg[8] == messages.AUTH_OK
                self.answered.set()

    async def session(self, client):
        """A player's card login, then three cleared stages under a score no other session has."""
        from tests.e2e.load.cabinets import results
        card = bytearray(28)
        card[0] = 0x60
        card[8:8 + len(self.row["card"])] = self.row["card"].encode()
        self.answered.clear()
        client.write(bytes(card))
        await client.writer.drain()
        # Five seconds for the answer: past them the link is taken for gone and made again.
        await asyncio.wait_for(self.answered.wait(), 5)
        if not self.login_ok:
            return
        self.sessions += 1
        score = 100000 + self.number * 1000 + self.sessions
        client.write(results(self.row["id"], [(1 + self.number % 5, 1, score), (7, 2, score), (12, 3, score)]))
        await client.writer.drain()
        # Sent: the game is sent nothing back for results, so the database says at the end whether it was kept.
        self.sent.append({"t": time.time(), "cabinet": self.number, "account": self.row["id"], "score": score})


def addresses():
    """The run's addresses from faults.sh's environment."""
    host, port = os.environ["FAULTS_GAME"].rsplit(":", 1)
    ops = dict(item.split("=", 1) for item in os.environ["FAULTS_OPS"].split())
    proxy_port, target = os.environ["FAULTS_PROXY"].split()
    target_host, target_port = target.rsplit(":", 1)
    return {"game": (host, int(port)), "site": os.environ["FAULTS_SITE"], "admin": os.environ["FAULTS_ADMIN"],
            "ops": ops, "database": os.environ["FAULTS_DATABASE"], "proxy": (int(proxy_port), target_host,
                                                                            int(target_port)),
            "cabinets": int(os.environ.get("FAULTS_CABINETS", "8"))}


def open_database(url):
    """The services' database, for the players, the rows of presence and the results kept."""
    from opendmt3.server import db
    from opendmt3.server.db import config as dbconfig
    return db.open_database(dbconfig.parse(url), made_by="faults")


async def get(client, url, text=False):
    """(ok, status, milliseconds) of one GET, and its text when asked; a failure to connect or a timeout is not ok,
    with its kind as status."""
    started = time.monotonic()
    try:
        r = await client.get(url)
        answer = (r.status_code == 200, r.status_code, (time.monotonic() - started) * 1000)
        return answer + ((r.text,) if text else ())
    except Exception as e:  # noqa: BLE001 (any failure of the request is the probe's answer)
        answer = (False, e.__class__.__name__, (time.monotonic() - started) * 1000)
        return answer + (("",) if text else ())


async def ready(ops, until):
    """Up to `until` for every service's /health/ready."""
    import httpx
    async with httpx.AsyncClient(timeout=2) as client:
        while time.time() < until:
            answers = [await get(client, url + "/health/ready") for url in ops.values()]
            if all(ok for ok, _, _ in answers):
                return True
            await asyncio.sleep(1)
    return False


async def visitor(site, timeline, until):
    """A player signed in on the players' site, asking for the pages in turn every half second; signed in again when
    the site sends it to its sign-in (said as a failure: a restart must keep its sign-in)."""
    import httpx
    async with httpx.AsyncClient(base_url=site, timeout=5) as client:
        signed = False
        n = 0
        while time.time() < until:
            if not signed:
                try:
                    page = (await client.get("/signin")).text
                    token = page.split('name="csrf" value="', 1)[1].split('"', 1)[0]
                    r = await client.post("/signin", data={"csrf": token, "login_id": "VISIT", "password": PASSWORD})
                    # Signed in when Home answers instead of sending the visitor to the sign-in.
                    signed = (await client.get("/")).status_code == 200
                    timeline.add("signin", ok=signed, status=r.status_code)
                except Exception as e:  # noqa: BLE001 (the site away: tried again)
                    timeline.add("signin", ok=False, status=e.__class__.__name__)
                if not signed:
                    await asyncio.sleep(0.5)
                    continue
            path = PAGES[n % len(PAGES)]
            ok, status, ms = await get(client, path)
            timeline.add("site", ok=ok, status=status, ms=round(ms, 1), page=path)
            if status in (302, 303):
                # Sent to its sign-in: the sign-in was lost.
                signed = False
            n += 1
            await asyncio.sleep(0.5)


async def watcher(addresses_, timeline, cabinets, database, until):
    """Every second: the cabinets online, the admin site's health, each service's word on the cache, the rows of
    presence."""
    import httpx
    async with httpx.AsyncClient(timeout=2) as client:
        while time.time() < until:
            timeline.add("cabinets", online=sum(1 for c in cabinets if c.online), of=len(cabinets))
            ok, status, ms = await get(client, addresses_["admin"] + "/health")
            timeline.add("admin", ok=ok, status=status, ms=round(ms, 1))
            for service, url in addresses_["ops"].items():
                ok, status, _, text = await get(client, url + "/metrics", text=True)
                # The service's word on the cache: 1 answers, 0 away; none before it was ever asked.
                found = [line.split()[-1] for line in text.splitlines() if line.startswith("opendmt3_cache_up ")]
                timeline.add("ops", service=service, ok=ok, cache_up=float(found[0]) if found else None)
            try:
                rows = await asyncio.to_thread(presence_rows, database)
                timeline.add("presence", services=rows)
            except Exception as e:  # noqa: BLE001 (the database away is no fault here: said)
                timeline.add("presence", services=None, error=e.__class__.__name__)
            await asyncio.sleep(1)


def presence_rows(database):
    """The services with a row of presence now, by name."""
    connection = database.connect("site")
    try:
        return sorted(row[0] for row in connection.execute("SELECT service FROM service_presence").fetchall())
    finally:
        connection.close()


def make_players(database, count):
    """The cabinets' players (CAB01...) and the visitor's (VISIT), made once with the server's own account code."""
    from opendmt3.server.services import accounts
    connection = database.connect("site")
    try:
        store = accounts.Accounts(connection)
        rows = []
        for number in range(1, count + 1):
            login = "CAB%02d" % number
            rows.append(store.by_login(login) or store.create(login, PASSWORD, "CAB %02d" % number))
        if store.by_login("VISIT") is None:
            store.create("VISIT", PASSWORD, "VISIT")
        return [{"id": row["id"], "card": row["card"]} for row in rows]
    finally:
        connection.close()


def kept(database, sent):
    """Each result sent with whether the database kept it (a play of its account under its score)."""
    connection = database.connect("site")
    try:
        found = {(row[0], row[1]) for row in connection.execute("SELECT account_id, score FROM plays").fetchall()}
    finally:
        connection.close()
    return [dict(s, kept=(s["account"], s["score"]) in found) for s in sent]


async def run(out):
    where = addresses()
    timeline = Timeline(os.path.join(out, "timeline.jsonl"))
    proxy = Proxy(*where["proxy"][1:])
    server = await asyncio.start_server(proxy.handle, "0.0.0.0", where["proxy"][0])
    timeline.add("proxy", port=where["proxy"][0])
    try:
        # The three services up (they start once the proxy listens: faults.sh starts them after this line).
        if not await ready(where["ops"], time.time() + 240):
            timeline.add("abort", why="the services were not ready")
            return 2
        database = open_database(where["database"])
        try:
            rows = await asyncio.to_thread(make_players, database, where["cabinets"])
            sent = []
            cabinets = [Cabinet(number, row, *where["game"], sent) for number, row in enumerate(rows, 1)]
            until = time.time() + LONGEST
            tasks = [asyncio.ensure_future(c.run(until)) for c in cabinets]
            tasks.append(asyncio.ensure_future(visitor(where["site"], timeline, until)))
            tasks.append(asyncio.ensure_future(watcher(where, timeline, cabinets, database, until)))
            # Said to faults.sh: the load runs; its schedule of faults begins.
            open(os.path.join(out, "load-ready"), "w").close()
            while time.time() < until and not os.path.exists(os.path.join(out, "stop")):
                await asyncio.sleep(0.5)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            # The game's results written by now (a session's last ones a moment ago).
            await asyncio.sleep(3)
            with open(os.path.join(out, "results.json"), "w") as f:
                json.dump(await asyncio.to_thread(kept, database, sent), f)
        finally:
            database.close()
        return 0
    finally:
        server.close()


def events(out):
    """faults.sh's lines: {name: {"start", "end", "words"}} in their order."""
    found = {}
    with open(os.path.join(out, "events.txt")) as f:
        for line in f:
            parts = line.split()
            if len(parts) < 3:
                continue
            moment, name, edge, words = float(parts[0]), parts[1], parts[2], " ".join(parts[3:])
            found.setdefault(name, {})[edge] = moment
            if words:
                found[name].setdefault("words", []).append(words)
    return found


def between(lines, kind, start, end, **match):
    """The timeline's lines of a kind within [start, end], matching the given facts."""
    return [line for line in lines if line["kind"] == kind and start <= line["t"] <= end
            and all(line.get(k) == v for k, v in match.items())]


def judge(out):
    with open(os.path.join(out, "timeline.jsonl")) as f:
        lines = [json.loads(line) for line in f if line.strip()]
    with open(os.path.join(out, "results.json")) as f:
        sent = json.load(f)
    faults = events(out)
    checks = []

    def check(fault, what, passed, facts):
        checks.append((fault, what, "PASS" if passed else "FAIL", facts))

    def share(found, test):
        """(passing, total) of the lines a test passes."""
        return sum(1 for line in found if test(line)), len(found)

    def percent(found, test):
        good, total = share(found, test)
        return (100.0 * good / total if total else 0.0), "%d/%d" % (good, total)

    def p95(found):
        values = sorted(line["ms"] for line in found if line["ok"])
        return values[int(0.95 * (len(values) - 1))] if values else None

    every = max((line["of"] for line in lines if line["kind"] == "cabinets"), default=0)
    for name, edges in faults.items():
        start, end = edges.get("start"), edges.get("end")
        if start is None or end is None:
            check(name, "its start and end said", False, "events.txt lacks one")
            continue
        # The quiet while after it: until just before the next fault's start (or 40 s), for what comes back.
        later = [f["start"] for f in faults.values() if f.get("start", 0) > end]
        after_end = min(later) - 0.5 if later else end + 40
        cabinets_during = between(lines, "cabinets", start, end)
        cabinets_after = between(lines, "cabinets", end, after_end)
        site_during = between(lines, "site", start, end)
        site_after = between(lines, "site", end + 30, after_end)
        admin_during = between(lines, "admin", start, end)
        if name.startswith("cache"):
            # The cache's faults: nothing but the cache notices.
            share_on, said = percent(cabinets_during + cabinets_after, lambda l: l["online"] == every)
            check(name, "every cabinet online", share_on == 100.0, said)
            share_ok, said = percent(site_during + between(lines, "site", end, after_end), lambda l: l["ok"])
            check(name, "the site's pages answer", share_ok >= 99.0, "%s, p95 %s ms during" % (
                said, p95(site_during)))
            check(name, "the site's pages within a second (p95)", (p95(site_during) or 0) < 1000,
                  "%s ms" % p95(site_during))
            # The admin site through the fault and the quiet while after it (a restart's own moment can hold none of
            # its once-a-second asks).
            share_ok, said = percent(admin_during + between(lines, "admin", end, after_end), lambda l: l["ok"])
            check(name, "the admin site answers", share_ok >= 99.0, said)
            # Each service's word on the cache: its keeper asks every 15 s and the site's lists more often, so each
            # says it away within the fault, and answering again at its keeper's next ask.
            for service in ("game", "site", "admin"):
                said = between(lines, "ops", start, after_end, service=service)
                away = [l for l in said if l["t"] <= end + 5 and l["cache_up"] == 0]
                back = [l for l in said if l["t"] >= end and l["cache_up"] == 1]
                first_back = min((l["t"] for l in back), default=None)
                if name == "cache-slowish":
                    # Within the server's wait: never away.
                    check(name, "%s: its cache never away" % service, not away, "%d samples at 0" % len(away))
                    continue
                if name != "cache-restart":
                    # Stopped or slowed past the wait for 45 s: said away.
                    check(name, "%s: its cache said away" % service, bool(away), "%d samples at 0" % len(away))
                # Back at the keeper's next ask (the restart's away, if a call met it, likewise), with the sample's own
                # seconds.
                check(name, "%s: its cache answering again within 25 s" % service, first_back is not None and
                      first_back - end <= 25, "%.1f s after" % (first_back - end) if first_back else "never")
        else:
            # A service stopped and started again: the others serve, its row goes at once and comes back.
            service = name.split("-", 1)[0]
            words = " ".join(edges.get("words", []))
            check(name, "docker stop within 2 s, exit 0", "exit 0" in words and float(
                words.split("stop ", 1)[1].split()[0]) < 2.0 if "stop " in words else False, words)
            rows = between(lines, "presence", start, after_end)
            gone = [l for l in rows if l["services"] is not None and service not in l["services"]
                    and l["t"] <= start + 5]
            check(name, "its row of presence gone within 5 s", bool(gone), "%d samples" % len(gone))
            back = [l for l in rows if l["t"] >= end and l["services"] and service in l["services"]]
            first_back = min((l["t"] for l in back), default=None)
            check(name, "its row back within 30 s of its start", first_back is not None and first_back - end <= 30,
                  "%.1f s" % (first_back - end) if first_back else "never")
            if service != "game":
                share_on, said = percent(cabinets_during + cabinets_after, lambda l: l["online"] == every)
                check(name, "every cabinet online", share_on == 100.0, said)
            else:
                online_again = [l for l in cabinets_after if l["online"] == every]
                first = min((l["t"] for l in online_again), default=None)
                check(name, "every cabinet online again within 30 s", first is not None and first - end <= 30,
                      "%.1f s" % (first - end) if first else "never")
            if service != "site":
                share_ok, said = percent(site_during, lambda l: l["ok"])
                check(name, "the site's pages answer", share_ok >= 99.0, said)
            else:
                share_ok, said = percent(site_after, lambda l: l["ok"])
                check(name, "the site's pages answer again (30 s after its start on)", share_ok == 100.0, said)
            if service != "admin":
                share_ok, said = percent(admin_during, lambda l: l["ok"])
                check(name, "the admin site answers", share_ok >= 99.0, said)
            else:
                share_ok, said = percent(between(lines, "admin", end + 30, after_end), lambda l: l["ok"])
                check(name, "the admin site answers again (30 s after its start on)", share_ok == 100.0, said)
    # Results: none lost but those sent while the game service stopped (the game is sent nothing back for them).
    stop = faults.get("game-stop", {})
    window = (stop.get("start", 0) - 2, stop.get("end", 0) + 1)
    lost = [s for s in sent if not s["kept"]]
    outside = [s for s in lost if not window[0] <= s["t"] <= window[1]]
    check("all", "results kept but while the game stopped", not outside and len(sent) > 0,
          "%d sent, %d lost (%d of them outside the game's stop)" % (len(sent), len(lost), len(outside)))
    signins = [l for l in lines if l["kind"] == "signin"]
    check("all", "the visitor signed in once, kept through the site's restart", len(signins) == 1 and signins[0]["ok"],
          "%d sign-ins" % len(signins))
    failed = 0
    for fault, what, verdict, facts in checks:
        print("%-14s %-62s %s  %s" % (fault, what, verdict, facts))
        failed += verdict != "PASS"
    print("failed: %d of %d checks" % (failed, len(checks)))
    return 1 if failed else 0


def main():
    what, out = sys.argv[1], sys.argv[2]
    if what == "run":
        return asyncio.run(run(out))
    if what == "judge":
        return judge(out)
    raise SystemExit("faults.py run OUT | judge OUT")


if __name__ == "__main__":
    sys.exit(main())
