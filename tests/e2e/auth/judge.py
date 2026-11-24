"""The numbers of tests/e2e/auth/crowd.py, said and judged for tests/e2e/auth/run.sh (standard library only).

    python3 judge.py CROWD.json PAUSED.json

Fails when a sign-in of the crowd failed, when the provider was asked for its discovery document or its keys more than
once for the whole crowd or not once a sign-in for a token, when the paused directory did not first time out three
times (within 15 s each) and then answer at once from the breaker (within 100 ms each), or when it was not signed in
to again within 15 s of being let go.
"""

import json
import sys


def main(crowd_path, paused_path):
    with open(crowd_path) as f:
        crowd = json.load(f)
    with open(paused_path) as f:
        found = json.load(f)["paused"]
    paused, back_ms = found["attempts"], found["back_ms"]
    pooled, each, provider = crowd["directory"]["pooled"], crowd["directory"]["one each"], crowd["provider"]
    print("  directory, %d sign-ins on %d threads: pooled median %s ms, p95 %s ms, %s a second; one Directory each "
          "median %s ms, p95 %s ms, %s a second" % (pooled["count"], pooled["threads"], pooled["median_ms"],
                                                   pooled["p95_ms"], pooled["per_second"], each["median_ms"],
                                                   each["p95_ms"], each["per_second"]))
    print("  provider, %d sign-ins through Keycloak's page on %d threads: median %s ms, p95 %s ms; calls to it: %s"
          % (provider["count"], provider["threads"], provider["median_ms"], provider["p95_ms"],
             provider["calls_to_the_provider"]))
    print("  paused directory: %s; signed in again %d ms after it was let go (%d tries)"
          % (", ".join("%s in %.0f ms" % (p["outcome"], p["ms"]) for p in paused), back_ms, found["tries"]))
    bad = []
    if pooled["failed"] or each["failed"] or provider["failed"]:
        bad.append("sign-ins failed in the crowd: %s" % (pooled["failures"] + each["failures"] + provider["failures"]))
    calls = provider["calls_to_the_provider"]
    if calls.get("openid-configuration", 0) > 1 or calls.get("certs", 0) > 1 or calls.get("token") != provider["count"]:
        bad.append("the provider was asked %s for %d sign-ins" % (calls, provider["count"]))
    outcomes = [p["outcome"] for p in paused]
    if outcomes[:3] != ["network"] * 3 or set(outcomes[3:]) != {"paused"}:
        bad.append("the paused directory answered %s" % outcomes)
    if any(p["ms"] > 15000 for p in paused[:3]) or any(p["ms"] > 100 for p in paused[3:]):
        bad.append("the paused directory's answers took too long")
    if back_ms > 15000:
        # The breaker's pause (5 s in this run) and ldap3's own wait before it tries an address again (5 s).
        bad.append("the directory let go was signed in to again only after %d ms" % back_ms)
    if bad:
        print("FAIL: " + "; ".join(bad))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
