"""The standing check: what each provider says now of the people linked through it, every so often (each provider's
check_minutes), so a person removed or disabled there, or taken out of the groups this server takes, is blocked here
within one run, and one back in good standing is let back in (services/identities.py says what each does).

A directory is asked in batches (directory.Directory.standing: the people by their stable IDs, each group's members
once). An OpenID Connect provider is asked one person at a time, through the offline refresh token kept for them
(sealed, services/seal.py): refused (oidc.Ended) blocks; renewed brings the groups as they are now and a new token to
keep. A provider that cannot be asked changes nothing: its people's standing says so, and the next run asks again.
"""

import collections
import time

from opendmt3.server.services.identities import Identities
from opendmt3.server.services.reach import Unreachable

# What a run did, for the admin's page and the log: people in good standing, blocked here now, ways in ended (a link of
# a provider that is not the account's home), let back in, not asked (no refresh token kept, or one this server cannot
# open), and the provider not answering.
Ran = collections.namedtuple("Ran", "ok blocked ended lifted skipped unreachable")
# The words a block's reason is kept in (the player's admin page shows them).
WHY = {"gone": "not in the directory", "disabled": "disabled in the directory",
       "outside": "in none of the groups this server takes", "ended": "the provider refused the refresh"}


def place(identity_id):
    """Where a sealed refresh token belongs: its identity's row and field."""
    return "identity %d refresh" % identity_id


def check(connection, configured, sealer=None, now=None):
    """One run for one provider (`configured`: services/providers.Configured); Ran. `sealer`: services/seal.Sealer
    for the refresh tokens (an OpenID Connect provider's run needs it)."""
    now = int(now if now is not None else time.time())
    counts = dict.fromkeys(Ran._fields, 0)
    if configured.client is None:
        return Ran(**counts)
    identities = Identities(connection)
    linked = identities.of_provider(configured.key)
    if configured.kind == "ldap":
        _directory(identities, configured, linked, counts, now)
    else:
        _provider(identities, configured, linked, counts, sealer, now)
    return Ran(**counts)


def _directory(identities, configured, linked, counts, now):
    try:
        seen = configured.client.standing([i.subject for i in linked])
    except Unreachable as e:
        for identity in linked:
            identities.set_standing(identity.id, "unreachable", str(e)[:200], now=now)
        counts["unreachable"] = len(linked)
        return
    for identity in linked:
        standing = seen.get(identity.subject)
        if standing is None or standing.state != "ok":
            _end(identities, configured, identity, WHY[standing.state if standing else "gone"], counts)
            continue
        # Moved or renamed in the directory: the link follows it (the form's next bind finds them by it anyway).
        _good(identities, configured, identity, standing.admin, counts, now, dn=standing.dn)


def _provider(identities, configured, linked, counts, sealer, now):
    from opendmt3.server.services import oidc
    from opendmt3.server.services.signin import who_from_oidc
    for identity in linked:
        sealed = identities.refresh_of(identity.id)
        token = sealer.open(sealed, place(identity.id)) if (sealer is not None and sealed) else None
        if token is None:
            # No offline token (the provider gave none, or a restore on another server's secret): their next
            # sign-in renews it.
            counts["skipped"] += 1
            continue
        try:
            renewed = configured.client.refresh(token, identity.subject)
        except oidc.Ended:
            identities.set_refresh(identity.id, None)
            _end(identities, configured, identity, WHY["ended"], counts)
            continue
        except Unreachable as e:
            identities.set_standing(identity.id, "unreachable", str(e)[:200], now=now)
            counts["unreachable"] += 1
            if e.reason in ("paused", "busy"):
                # The provider is down or swamped: the rest wait for the next run.
                counts["unreachable"] += len(linked) - linked.index(identity) - 1
                return
            continue
        except oidc.SignInError as e:
            # A new ID token that fails a check is the provider's trouble, not the person's: nothing changes.
            identities.set_standing(identity.id, "unreachable", "the provider's token: %s" % e.detail[:180], now=now)
            counts["unreachable"] += 1
            continue
        identities.set_refresh(identity.id, sealer.seal(renewed.refresh_token, place(identity.id)))
        admin = None
        if renewed.claims is not None:
            who = who_from_oidc(configured, oidc.SignedIn(identity.subject, renewed.claims, renewed.groups, None,
                                                          renewed.refresh_token, None))
            if not who.allowed:
                _end(identities, configured, identity, WHY["outside"], counts)
                continue
            admin = who.admin
        _good(identities, configured, identity, admin, counts, now)


def _end(identities, configured, identity, why, counts):
    done = identities.block(identity.account_id, configured.key, why)
    # None: blocked already, or banned by an admin: nothing new to count.
    if done in ("blocked", "ended"):
        counts[done] += 1


def _good(identities, configured, identity, admin, counts, now, dn=None):
    if identities.lift(identity.account_id, configured.key):
        counts["lifted"] += 1
    if admin is not None:
        identities.apply_rights(identity.account_id, configured.key, admin)
    identities.set_standing(identity.id, "ok", None, now=now, dn=dn)
    counts["ok"] += 1
