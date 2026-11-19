"""The crews' calls of the API (/api/v1/crews and the account's crew, invites and finding a DJ): every action of the
CREW pages and of the admin's crew pages, as JSON (docs/api.md's Crews, calls.py's table). api.routes joins them to the
API's routes, handing over its token check (_caller); the answers are the pages' own (crew_views.py).

A crew's change is its leader's, or an admin's (an admin's token: any crew); the service checks the leader's right
inside the change's own transaction (services/crews.py), so a hand-over a moment before takes it away. As everywhere,
a call without a body is a plain function (a worker thread), one with a JSON body reads it on the loop and hands the
rest to a worker thread.
"""

from starlette.responses import JSONResponse
from starlette.routing import Route

from opendmt3.server.services import cards
from opendmt3.server.services import crews as crw
from opendmt3.server.web import crew_views as views
# The API's own answers and the reading of a JSON body's fields (api.py imports this module once it is whole).
from opendmt3.server.web.api import _error, _json_object, _text, _whole
from opendmt3.server.web.work import threaded

# The largest number a path may name: SQLite's numbers stop below 2**63, so a larger one names nothing.
NUMBER_END = 2 ** 63
# A refusal's code by the words of the service's error (anything else is 400 refused, with its sentence).
CODES = {"error.crew.unknown": (404, "unknown_crew"), "error.crew.no_invite": (404, "unknown_invite"),
         "error.crew.not_member": (404, "unknown_member"), "error.crew.not_leader": (403, "not_leader"),
         "error.crew.no_player": (404, "unknown_player")}


def refused(e):
    """A crew change's refusal as the API answers it: its own code for a crew, invite, member or player that is not
    there and for a player who does not lead the crew, else 400 refused; the service's sentence either way."""
    status, code = CODES.get(getattr(e, "key", None), (400, "refused"))
    return _error(status, code, str(e))


def routes(site, caller):
    """The crews' calls for one Site; `caller` is the API's token check (api.routes' _caller)."""

    def _crews():
        """The crews' service on the request's connection (its close() leaves it to the request)."""
        return crw.Crews(site.connect())

    def _leader(row):
        """Whose right a change uses: the caller's own as the crew's leader (checked by the service), or none for an
        admin's token (an admin may change any crew)."""
        return None if row["admin"] else row["id"]

    def _past_numbers(request):
        """The answer for a path naming a crew or a player past the numbers the database holds (as one nobody has),
        else None."""
        params = request.path_params
        if params.get("crew", 0) >= NUMBER_END:
            return _error(404, "unknown_crew", "no crew with that number on this server")
        if params.get("player", 0) >= NUMBER_END:
            return _error(404, "unknown_member", "no member with that number in this crew")
        return None

    def _crew_answer(crew_id, row, status=200):
        """The crew as its page shows it to the caller (an admin's token: everything an admin sees), or 404."""
        found = views.state(site, crew_id, viewer=row, everyone=row["admin"])
        if found is None:
            return _error(404, "unknown_crew", "no crew with that number on this server")
        return JSONResponse(found, status_code=status)

    def _change(request, body, work, status=200, admin_needed=False):
        """A crew change on a worker thread: the caller checked (a leader's or an admin's token), `work(row, store)`
        made, then the crew as it is now (or what `work` answers when it answers). The service's refusal is the
        call's (refused())."""
        row, failed = caller(request, admin=admin_needed)
        if failed:
            return failed
        missing = _past_numbers(request)
        if missing is not None:
            return missing
        if body is False:
            # A call that needs a JSON object and got none.
            return _error(400, "bad_request", "send a JSON object")
        crew_id = request.path_params.get("crew")
        store = _crews()
        try:
            try:
                answer = work(row, store, body)
            except (crw.CrewError, cards.CardError) as e:
                return refused(e)
        finally:
            store.db.close()
        if answer is not None:
            return answer
        return _crew_answer(crew_id, row, status)

    async def _with_body(request):
        """The call's JSON object, or False when the body is no JSON object (answered 400 by _change)."""
        body = await _json_object(request)
        return body if body is not None else False

    # ------------------------------------------------------------------------- the crews and one crew

    async def api_crews(request):
        """GET: every crew by name (an admin's token also gets each leader's login ID). POST {"name"}: a new crew
        led by the caller (201)."""
        if request.method == "GET":
            return await threaded(_every, request)
        body = await _with_body(request)

        def make(row, store, body):
            crew_id = store.make(row["id"], _text(body, "name"), row["who"])
            return _crew_answer(crew_id, row, 201)
        return await threaded(_change, request, body, make)

    def _every(request):
        """api_crews' list on its worker thread."""
        row, failed = caller(request)
        if failed:
            return failed
        crews = views.every(site)
        if not row["admin"]:
            # A player's token: the leaders by their DJ name and number alone (login IDs are the admins').
            for crew in crews:
                if crew["leader"] is not None:
                    crew["leader"].pop("login_id", None)
        return JSONResponse({"crews": crews})

    async def api_crew(request):
        """GET: the crew as its page shows it. DELETE: the crew disbanded (its leader's or an admin's)."""
        if request.method == "GET":
            return await threaded(_one, request)

        def disband(row, store, body):
            name = store.disband(request.path_params["crew"], row["who"], leader=_leader(row))
            return JSONResponse({"disbanded": request.path_params["crew"], "name": name})
        return await threaded(_change, request, {}, disband)

    def _one(request):
        """api_crew's GET on its worker thread."""
        row, failed = caller(request)
        if failed:
            return failed
        return _past_numbers(request) or _crew_answer(request.path_params["crew"], row)

    async def api_crew_join(request):
        """POST: the caller joins the crew on its waiting invite."""
        def join(row, store, body):
            store.join(request.path_params["crew"], row["id"], row["who"])
        return await threaded(_change, request, {}, join)

    async def api_crew_invites(request):
        """POST {"player"}: the crew's leader invites a DJ (201)."""
        body = await _with_body(request)

        def invite(row, store, body):
            # A leader's own: an admin does not ask players in.
            store.invite(request.path_params["crew"], _whole(body, "player"), row["id"], row["who"])
        return await threaded(_change, request, body, invite, 201)

    async def api_crew_invite(request):
        """DELETE: a waiting invite taken back (its leader's or an admin's)."""
        def cancel(row, store, body):
            store.cancel(request.path_params["crew"], request.path_params["player"], row["who"], leader=_leader(row))
        return await threaded(_change, request, {}, cancel)

    async def api_crew_leader(request):
        """POST {"player"}: a member becomes the crew's leader (its leader's or an admin's)."""
        body = await _with_body(request)

        def hand_over(row, store, body):
            store.hand_over(request.path_params["crew"], _whole(body, "player"), row["who"], leader=_leader(row))
        return await threaded(_change, request, body, hand_over)

    async def api_crew_member(request):
        """DELETE: a member taken out of the crew (its leader's or an admin's)."""
        def remove(row, store, body):
            store.remove(request.path_params["crew"], request.path_params["player"], row["who"], leader=_leader(row))
        return await threaded(_change, request, {}, remove)

    async def api_crew_name(request):
        """POST {"name"}: the crew's new name (its leader's or an admin's)."""
        body = await _with_body(request)

        def rename(row, store, body):
            store.rename(request.path_params["crew"], _text(body, "name"), row["who"], leader=_leader(row))
        return await threaded(_change, request, body, rename)

    async def api_crew_emblem(request):
        """POST {"plate", "pattern"} (either): the crew's emblem (its leader's or an admin's), numbers from GET
        /api/v1/crew_emblems."""
        body = await _with_body(request)

        def set_emblem(row, store, body):
            store.set_emblem(request.path_params["crew"], _whole(body, "plate", required=False),
                             _whole(body, "pattern", required=False), cards.load(site.data_dir), row["who"],
                             leader=_leader(row))
        return await threaded(_change, request, body, set_emblem)

    # ------------------------------------------------------------------------- an admin's: points and the most

    async def api_crew_points(request):
        """GET: the crew's points in all and this week, and a page of its ledger (?page=, ?per=: the admin's page's
        ten rows a page without it). POST {"add", "reason"}: an admin's change of them (below 0 takes; never past 0 in
        all)."""
        if request.method == "GET":
            return await threaded(_points, request)
        body = await _with_body(request)

        def add(row, store, body):
            store.add_points(request.path_params["crew"], _whole(body, "add"), _text(body, "reason"), row["who"])
        return await threaded(_change, request, body, add, admin_needed=True)

    def _points(request):
        """api_crew_points' GET on its worker thread: a page of the ledger as the requests log gives its pages (?per=
        rows a page, 1 to 200; ?page=, 1 the newest), values that cannot be read refused as that log refuses them."""
        row, failed = caller(request, admin=True)
        if failed:
            return failed
        missing = _past_numbers(request)
        if missing is not None:
            return missing
        params = request.query_params
        per, page = params.get("per"), params.get("page")
        if per is not None and views.read_per(per) is None:
            return _error(400, "bad_request", "per is a whole number from 1 to %d" % views.PER_MOST)
        if page is not None and views.read_page(page) is None:
            return _error(400, "bad_request", "page is a whole number from 1")
        crew_id = request.path_params["crew"]
        found = views.state(site, crew_id, viewer=row, everyone=True)
        # The page asked for as it is (past the last one: said by past and last_page); none for a crew disbanded the
        # moment between.
        shown = views.ledger(site, crew_id, views.read_page(page) or 1,
                             views.read_per(per) or views.LEDGER_PAGE) if found is not None else None
        if shown is None:
            return _error(404, "unknown_crew", "no crew with that number on this server")
        return JSONResponse(dict(shown, crew=found["crew"], points=found["points"]))

    async def api_crew_members_most(request):
        """POST {"most"}: how many members the crew holds (an admin's), 1 to 100, never below its members."""
        body = await _with_body(request)

        def most(row, store, body):
            store.set_most(request.path_params["crew"], _whole(body, "most"), row["who"])
        return await threaded(_change, request, body, most, admin_needed=True)

    # ------------------------------------------------------------------------- the caller's crew and invites

    def api_me_invites(request):
        """GET: the caller's waiting invites, newest first."""
        row, failed = caller(request)
        if failed:
            return failed
        return JSONResponse({"invites": views.invites(site, row["id"])})

    async def api_me_invite(request):
        """DELETE: the caller declines a crew's waiting invite (that crew cannot ask again for seven days)."""
        def decline(row, store, body):
            store.decline(request.path_params["crew"], row["id"], row["who"])
            return JSONResponse({"declined": request.path_params["crew"]})
        return await threaded(_change, request, {}, decline)

    async def api_me_crew(request):
        """DELETE: the caller leaves their crew (a leader hands it over first)."""
        def leave(row, store, body):
            return JSONResponse({"left": store.leave(row["id"], row["who"])})
        return await threaded(_change, request, {}, leave)

    def api_djs(request):
        """GET ?q=: the enabled DJs whose name has the words, at most 20, with their crew; for a leader's token, why
        their crew cannot invite each now (or null)."""
        row, failed = caller(request)
        if failed:
            return failed
        led = views.mine(site, row["id"])["crew"]
        crew_id = led["crew"] if led is not None and led["role"] == crw.LEADER else None
        return JSONResponse({"djs": views.find(site, request.query_params.get("q", ""), crew_id)})

    def api_rankings_crews(request):
        """GET ?by=: the crews by every point (total) or this week's (week), as the Rankings page's CREWS shows them."""
        _, failed = caller(request)
        if failed:
            return failed
        by = request.query_params.get("by", "total")
        if by not in ("total", "week"):
            return _error(400, "bad_request", "by is total or week")
        return JSONResponse(views.ranking(site, by))

    # In the API's route table after the account's and the records' own (api.routes): each path one route with every
    # method it takes, so a wrong method's 405 names them all.
    return [
        Route("/api/v1/me/crew", api_me_crew, methods=["DELETE"]),
        Route("/api/v1/me/invites", api_me_invites),
        Route("/api/v1/me/invites/{crew:int}", api_me_invite, methods=["DELETE"]),
        Route("/api/v1/crews", api_crews, methods=["GET", "POST"]),
        Route("/api/v1/crews/{crew:int}", api_crew, methods=["GET", "DELETE"]),
        Route("/api/v1/crews/{crew:int}/join", api_crew_join, methods=["POST"]),
        Route("/api/v1/crews/{crew:int}/invites", api_crew_invites, methods=["POST"]),
        Route("/api/v1/crews/{crew:int}/invites/{player:int}", api_crew_invite, methods=["DELETE"]),
        Route("/api/v1/crews/{crew:int}/leader", api_crew_leader, methods=["POST"]),
        Route("/api/v1/crews/{crew:int}/members/{player:int}", api_crew_member, methods=["DELETE"]),
        Route("/api/v1/crews/{crew:int}/name", api_crew_name, methods=["POST"]),
        Route("/api/v1/crews/{crew:int}/emblem", api_crew_emblem, methods=["POST"]),
        Route("/api/v1/crews/{crew:int}/points", api_crew_points, methods=["GET", "POST"]),
        Route("/api/v1/crews/{crew:int}/members_most", api_crew_members_most, methods=["POST"]),
        Route("/api/v1/djs", api_djs),
        Route("/api/v1/rankings/crews", api_rankings_crews),
    ]
