"""The admin's crews (the admin site's CREWS, after PLAYERS): /admin/crews, every crew with how many crews, members and
crew points this week there are, the crews found by their name; and /admin/crews/{crew}, one crew with all an admin
has of it: its members (a banned one too, with their IDs), the invites it sent, its name, its members' most and its
emblem, its crew points with an admin's change of them and their ledger (a page at a time, as the logs have theirs),
its change log, and disbanding it. An admin's change needs no leader's right: any crew.

Each change is a form posted to the crew's page, which answers with the page again and what was done (the admin pages'
way, as a player's page does), or why not, under the field it is about or in the toast; disbanding goes back to the
list, which names the crew that went. The API's twins are api_crews.py (an admin's token); both show what
crew_views.py makes.

routes(site) gives create_app (app.py) their routes for the admin site and for the one port that serves everything;
the players' site of a server whose admin pages are elsewhere sends their addresses on there (app.elsewhere).

As everywhere on the site, a handler without a body is a plain function (Starlette runs it on a worker thread), and
one with a form reads it on the loop and hands the rest to a worker thread.
"""

import hmac

from starlette.routing import Route

from opendmt3.server.services import cards
from opendmt3.server.services import crews as crw
from opendmt3.server.web import crew_views as views
from opendmt3.server.web import strings
# The page that is not there and the redirect a disband ends on (common.py).
from opendmt3.server.web.common import _not_found, _redirect, not_found
# A form's number as the players' crew pages read one, and the largest a path may name.
from opendmt3.server.web.crew_pages import NUMBER_END, _whole
from opendmt3.server.web.mode_views import songs_there
from opendmt3.server.web.pages import _number
# The worker threads a handler hands its work to, its processor time counted (work.py).
from opendmt3.server.web.work import threaded

# The changes about one member or invited player (the form names them by their account number).
ABOUT_A_DJ = ("leader", "remove", "cancel")
# The refusals said under a field (the form's action, the field's name): the name's, the members' most's, an amount's
# and a reason's; any other in the toast.
FIELD_REFUSALS = {("rename", "error.crew.name"): "name", ("rename", "error.crew.taken"): "name",
                  ("most", "error.crew.most"): "most", ("points", "error.crew.points"): "add",
                  ("points", "error.crew.reason"): "reason"}


def routes(site):
    """The admin's crew pages, for one Site."""

    # ------------------------------------------------------------------------------------------ every crew

    def admin_crews(request):
        """CREWS: the figures of every crew together, then the crews by their points (Find narrows them by name); a
        disband just made is said with the crew's name. To an account that is not an admin's, the page that is not
        there."""
        user = site.account(request)
        if not user["is_admin"]:
            return _not_found(site, request)
        w = strings.words(site.language(request))
        query = request.query_params.get("q", "").strip()
        # By name (crew_views.every), then by points, the most first: equal points keep the names' order.
        rows = sorted(views.every(site), key=lambda r: -r["points"])
        found = [r for r in rows if query.casefold() in r["name"].casefold()] if query else rows
        notice = None
        if request.query_params.get("done") == "disbanded":
            # The crew that went, by its last line in the change log (its row is gone).
            name = views.crew_name(site, _whole(request.query_params.get("crew")) or 0)
            notice = w("crew.done.disbanded", crew=name) if name is not None else None
        head = {"crews": len(rows), "members": sum(r["members"] for r in rows), "week": sum(r["week"] for r in rows)}
        return site.render(request, "admin_crews.html", user=user, rows=found, total=len(rows), query=query, head=head,
                           notice=notice, name_max=crw.NAME_MOST)

    # ------------------------------------------------------------------------------------------ one crew

    async def admin_crew(request):
        """One crew: GET shows it; POST makes one change (asked first in the site's dialog where it takes something
        away) and shows the page again with what happened."""
        crew_id = request.path_params["crew"]
        w = strings.words(site.language(request))
        form = await request.form() if request.method == "POST" else None
        user = await threaded(site.account, request)
        if not user["is_admin"] or crew_id >= NUMBER_END:
            return await not_found(site, request)
        notice, error, fields = None, None, {}
        if form is not None:
            if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
                error = w("form.expired")
            else:
                action = form.get("action", "")
                try:
                    notice, back = await threaded(_change, w, user, crew_id, action, form)
                    if back:
                        return _redirect(back)
                except (crw.CrewError, cards.CardError) as e:
                    field = FIELD_REFUSALS.get((action, getattr(e, "key", "")))
                    if field:
                        # Said under its field, what was typed kept in the form's fields.
                        fields = {"form": action, field: w.error(e), "typed": {k: form.get(k, "") for k in
                                                                               ("name", "most", "add", "reason")}}
                    else:
                        error = w.error(e)
        return await threaded(_shown, request, user, crew_id, notice, error, fields)

    def _change(w, user, crew_id, action, form):
        """One change of an admin's on a worker thread: (the notice, a page to go to instead). CrewError (CardError for
        an emblem without a picture) when refused; nothing changes then."""
        who = user["login_id"]
        player = _whole(form.get("player"))
        if action in ABOUT_A_DJ and player is None:
            # A DJ's number the form does not have (a page edited by hand): no such DJ.
            raise crw.CrewError("no DJ %s" % form.get("player", ""), "error.crew.no_player",
                                player=form.get("player", ""))
        store = crw.Crews(site.connect())
        try:
            # Every change as an admin's (no leader's right asked: leader=None).
            if action == "leader":
                store.hand_over(crew_id, player, who)
                return w("crew.done.leader", dj=views.dj_name(site, player)), None
            if action == "remove":
                store.remove(crew_id, player, who)
                return w("crew.done.removed", dj=views.dj_name(site, player)), None
            if action == "cancel":
                store.cancel(crew_id, player, who)
                return w("crew.done.cancelled", dj=views.dj_name(site, player)), None
            if action == "points":
                # The amount as typed (a minus takes): the service reads it as every number of the site is read.
                amount = form.get("add", "").strip()
                total = store.add_points(crew_id, amount, form.get("reason", ""), who)
                # Taken as a whole number by now: the change by its size, its sign in the words (gave, took), with what
                # the crew has after it.
                change = int(amount)
                key = "admin.crew.points.gave" if change > 0 else "admin.crew.points.took"
                return w(key, n="{:,}".format(abs(change)), total="{:,}".format(total)), None
            if action == "rename":
                store.rename(crew_id, form.get("name", ""), who)
                return w("crew.done.renamed", crew=store.by_id(crew_id)["name"]), None
            if action == "most":
                most = store.set_most(crew_id, form.get("most", ""), who)
                return w("admin.crew.most.done", n=most), None
            if action == "emblem":
                # The choices as the form sends them (a radio button's number; a group left alone sends none).
                store.set_emblem(crew_id, _number(form.get("plate")), _number(form.get("pattern")),
                                 cards.load(site.data_dir), who)
                return w("crew.done.emblem"), None
            if action == "disband":
                store.disband(crew_id, who)
                return None, "/admin/crews?done=disbanded&crew=%d" % crew_id
        finally:
            store.db.close()
        # An action this page does not have: nothing changes.
        return None, None

    def _shown(request, user, crew_id, notice=None, error=None, fields=None):
        """The crew's page on a worker thread, or the page that is not there for a number no crew has."""
        crew = views.state(site, crew_id, viewer=user, everyone=True)
        if crew is None:
            return _not_found(site, request)
        # Each change in the reader's language, as the Logs tab words it.
        language = site.language(request)
        for line in crew["history"]:
            line["said"] = strings.changed(language, line["what"])
        # The ledger a page at a time, as the logs page theirs: the page asked for (?page=, a page that cannot be read
        # the first), the newest after a change (a change of the points is its first row).
        page = (views.read_page(request.query_params.get("page")) or 1) if request.method == "GET" else 1
        ledger = views.ledger(site, crew_id, page)
        if ledger is None:
            return _not_found(site, request)
        # The ways to the newer and the older page, and to the last one for a page past it, each to the ledger's card.
        links = {side: "/admin/crews/%d?page=%d#points" % (crew_id, to)
                 for side, to in (("newer", page - 1), ("older", page + 1), ("last", ledger["last_page"]))}
        tables = cards.load(site.data_dir)
        return site.render(request, "admin_crew.html", user=user, crew=crew, ledger=ledger, links=links,
                           notice=notice, error=error, fields=fields or {}, choices=tables,
                           pictures=bool(tables.get("icon")), name_max=crw.NAME_MOST, most_max=crw.MEMBERS_MOST_MAX,
                           adjust_most=crw.ADJUST_MOST, reason_max=crw.REASON_MAX,
                           jackets=songs_there(site)["jackets"])

    return [
        Route("/admin/crews", admin_crews),
        Route("/admin/crews/{crew:int}", admin_crew, methods=["GET", "POST"]),
    ]
