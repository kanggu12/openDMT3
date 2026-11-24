"""Many sign-ins at once through the real providers of tests/e2e/auth/run.sh, and a directory that stops answering,
measured: run in the tester container with the run's environment.

    python -m tests.e2e.auth.crowd OUT.json [paused]

- directory: N sign-ins on Samba AD from T threads, with the module's pooled connections ("pooled") and with a new
  Directory for each sign-in, as a client without pools signs in ("one each"): each sign-in's time (median, 95th
  percentile), the whole run's, failures;
- provider: sign-ins through Keycloak's own page from a few threads, and the calls the server made to Keycloak per
  sign-in (discovery and keys are read once, then only the code is traded);
- paused (with the argument, while run.sh holds the DC paused): how long a sign-in takes to fail, and how long the
  calls after the breaker opened take (they do not wait for the directory at all).
"""

import json
import os
import statistics
import sys
import threading
import time

from opendmt3.server.services import directory as d
from opendmt3.server.services import oidc, reach
from tests.server.test_directory import AD_ADMINS, AD_BASE, AD_PLAYERS
from tests.server.test_oidc import CLIENT, REDIRECT, Browser

AD = os.environ["OPENDMT3_TEST_AD"]


def settings(**changes):
    with open(os.environ["OPENDMT3_TEST_AD_CA"], encoding="ascii") as f:
        ca = f.read()
    values = dict(kind="ad", ca=ca, bind="svc-odt3@odt3.test", password=os.environ["OPENDMT3_TEST_AD_SVC"],
                  required=(AD_PLAYERS,), admins=(AD_ADMINS,))
    values.update(changes)
    return d.Settings("ldaps://%s:636" % AD, AD_BASE, **values)


def spread(work, count, threads):
    """Run work(i) for i in range(count) on `threads` threads: each one's seconds, the failures, the whole time."""
    times, failures, lock, index = [], [], threading.Lock(), iter(range(count))

    def worker():
        while True:
            with lock:
                i = next(index, None)
            if i is None:
                return
            started = time.monotonic()
            try:
                work(i)
                took = time.monotonic() - started
                with lock:
                    times.append(took)
            except Exception as e:  # noqa: BLE001  (a failure is counted, the run goes on)
                with lock:
                    failures.append("%s: %s" % (e.__class__.__name__, e))

    started = time.monotonic()
    pool = [threading.Thread(target=worker) for _ in range(threads)]
    for t in pool:
        t.start()
    for t in pool:
        t.join()
    whole = time.monotonic() - started
    times.sort()
    median = round(statistics.median(times) * 1000, 1) if times else None
    p95 = round(times[max(0, int(len(times) * 0.95) - 1)] * 1000, 1) if times else None
    return {"count": count, "threads": threads, "ok": len(times), "failed": len(failures),
            "failures": sorted(set(failures))[:5], "median_ms": median, "p95_ms": p95,
            "seconds": round(whole, 2), "per_second": round(len(times) / whole, 1) if whole else None}


def directory_crowd(count=200, threads=8):
    people = [("alice", os.environ["OPENDMT3_TEST_AD_ALICE"]), ("carol", os.environ["OPENDMT3_TEST_AD_CAROL"])]
    shared = d.Directory(settings())

    def pooled(i):
        shared.authenticate(*people[i % 2])

    def one_each(i):
        own = d.Directory(settings())
        try:
            own.authenticate(*people[i % 2])
        finally:
            own.close()

    result = {"pooled": spread(pooled, count, threads), "one each": spread(one_each, count, threads)}
    shared.close()
    return result


def provider_crowd(count=30, threads=3):
    provider = oidc.Provider(oidc.Settings(os.environ["OPENDMT3_TEST_KEYCLOAK"], CLIENT,
                                           os.environ["OPENDMT3_TEST_KEYCLOAK_SECRET"]))
    calls, real = [], provider._call

    def counted(url, *args, **kwargs):
        calls.append(url.rsplit("/", 1)[-1])
        return real(url, *args, **kwargs)
    provider._call = counted
    password = os.environ["OPENDMT3_TEST_KEYCLOAK_BOB"]

    def sign_in(i):
        address, pending = provider.begin(REDIRECT)
        provider.finish(Browser().sign_in(address, "bob", password), pending)

    result = spread(sign_in, count, threads)
    result["calls_to_the_provider"] = {name: calls.count(name) for name in sorted(set(calls))}
    return result


def paused(folder):
    """The DC is paused (run.sh): the first sign-ins wait for the connection's time limit, then the breaker holds the
    next ones back without asking. Then this says so (`folder`/paused.done), run.sh lets the DC go and says so
    (`folder`/unpaused), and the same Directory signs in again once the breaker's pause is over: how long that took."""
    directory = d.Directory(settings(connect_timeout=2), breaker=reach.Breaker(failures=3, pause=5))
    password = os.environ["OPENDMT3_TEST_AD_ALICE"]
    attempts = []
    for _ in range(6):
        started = time.monotonic()
        try:
            directory.authenticate("alice", password)
            outcome = "signed in"
        except reach.Unreachable as e:
            outcome = e.reason
        attempts.append({"outcome": outcome, "ms": round((time.monotonic() - started) * 1000, 1)})
    open(os.path.join(folder, "paused.done"), "w").close()
    waited = time.monotonic()
    while not os.path.exists(os.path.join(folder, "unpaused")):
        if time.monotonic() - waited > 120:
            raise SystemExit("the DC was never let go")
        time.sleep(0.1)
    back_from, tries = time.monotonic(), 0
    while True:
        tries += 1
        try:
            directory.authenticate("alice", password)
            break
        except reach.Unreachable:
            if time.monotonic() - back_from > 60:
                raise
            time.sleep(0.25)
    directory.close()
    return {"attempts": attempts, "back_ms": round((time.monotonic() - back_from) * 1000), "tries": tries}


def main(out, mode=None, folder=None):
    if mode == "paused":
        found = {"paused": paused(folder or os.path.dirname(out))}
    else:
        found = {"directory": directory_crowd(), "provider": provider_crowd()}
    with open(out, "w") as f:
        json.dump(found, f, indent=1)
    print(json.dumps(found, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
