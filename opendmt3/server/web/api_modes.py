"""The calls of the game's two crew modes (docs/api.md's Missions and crew races, calls.py's table): CREW CHALLENGE's sets
and missions as a player finds them, an admin's sets with all that the admin's Missions pages do with them, and a crew's
races. api.routes joins them to the API's routes, handing over its token check (_caller); the answers are the pages' own
(mode_views.py).

A set is named by its key: one the server makes by its name (warm_up, weekly, crew), one an admin made by admin_ and its
number. The server's own are shown or hidden and copied, not changed. A mission reads as it is sent: one read here, its
title or a stage put right, is a whole body for the call that changes it.
"""

from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from opendmt3.server.services import cards, missions
from opendmt3.server.services import catalog as cat
from opendmt3.server.web import crew_views
from opendmt3.server.web import mode_views as views
from opendmt3.server.web.api import _error, _flag, _json_object
from opendmt3.server.web.api_crews import NUMBER_END
from opendmt3.server.web.work import threaded

# A set's fields as a call sends them, beside its kind (which a set keeps from its first day).
SET_FIELDS = ("title", "words", "level", "picture", "starts", "ends")


def refused(e):
    """A refusal as the API answers it: a set or a mission that is not there, else 400 refused with the rules' sentence."""
    if e.key == "error.mission.unknown":
        return _error(404, "unknown_mission", "no such set or mission on this server")
    return _error(400, "refused", str(e))


def mission_values(body):
    """A mission as the service takes it, of a call's body: what a clear earns from its two names; anything that is not of
    its kind is the service's to refuse."""
    def earns(of):
        return [of.get("max_points", 0), of.get("crew_points", 0)] if isinstance(of, dict) else of
    return {"title": body.get("title"), "stages": body.get("stages"), "needs": body.get("needs"),
            "first": earns(body.get("first", {})), "again": earns(body.get("again", {})), "people": body.get("people")}


def set_values(body, known=None):
    """A set's values of a call's body, those it left out as they are (`known`: the set as an admin sees it)."""
    values = {name: body[name] for name in SET_FIELDS if name in body}
    kind = body.get("kind") if known is None else known["kind"]
    # Anything but a name is no kind (a list has no place in a table of names).
    values["kind"] = views.KINDS.get(kind) if isinstance(kind, str) else None
    return dict({name: known[name] for name in SET_FIELDS} if known is not None else {}, **values)


def routes(site, caller):
    """The modes' calls for one Site; `caller` is the API's token check (api.routes' _caller)."""

    def api_missions(request):
        """GET: CREW CHALLENGE as the caller finds it in the game now."""
        row, failed = caller(request)
        if failed:
            return failed
        return JSONResponse(views.players_sets(site, row))

    def api_mission_pictures(request):
        """GET: the numbers of the pictures a set may have, and whether this server has the pictures themselves."""
        _, failed = caller(request)
        if failed:
            return failed
        tables = cards.load(site.data_dir)
        return JSONResponse({"numbers": missions.pictures(tables), "pictures": bool(tables.get(cards.MISSION))})

    def api_mission_picture(request):
        """GET: one of them, for programs signed in with a token (the site's own pages use /cards/)."""
        _, failed = caller(request)
        if failed:
            return failed
        path = cards.picture(site.data_dir, cards.MISSION, request.path_params["number"])
        if path is None:
            return _error(404, "not_found", "no such picture")
        return FileResponse(path, media_type="image/png")

    def api_crew_races(request):
        """GET: a crew's races, newest first, a page at a time (?per=, ?page=)."""
        _, failed = caller(request)
        if failed:
            return failed
        params = request.query_params
        per, page = params.get("per"), params.get("page")
        if per is not None and crew_views.read_per(per) is None:
            return _error(400, "bad_request", "per is a whole number from 1 to %d" % crew_views.PER_MOST)
        if page is not None and crew_views.read_page(page) is None:
            return _error(400, "bad_request", "page is a whole number from 1")
        crew_id = request.path_params["crew"]
        found = None
        if crew_id < NUMBER_END:
            found = views.crew_races(site, crew_id, crew_views.read_page(page) or 1,
                                     crew_views.read_per(per) or views.RACES_SHOWN)
        if found is None:
            return _error(404, "unknown_crew", "no crew with that number on this server")
        return JSONResponse(found)

    # ------------------------------------------------------------------------------------- an admin's sets

    def api_mission_songs(request):
        """GET: the songs a mission's stages are picked from, each with POP's level on each pattern."""
        _, failed = caller(request, admin=True)
        if failed:
            return failed
        return JSONResponse({"songs": views.charts(site)})

    def _change(request, body, work, status=200):
        """A change on a worker thread: the admin's token checked, `work(row, store, body)` made (it answers the key of the
        set to show), then the set as it is now. The service's refusal is the call's."""
        row, failed = caller(request, admin=True)
        if failed:
            return failed
        if body is None:
            return _error(400, "bad_request", "send a JSON object")
        store = missions.Missions(site.connect())
        try:
            key = work(row, store, body)
        except missions.MissionError as e:
            return refused(e)
        finally:
            store.db.close()
        if isinstance(key, JSONResponse):
            return key
        return JSONResponse(views.admin_set(site, key), status_code=status)

    def _known(request):
        """The set a path names, as an admin sees it; MissionError when there is none."""
        found = views.admin_set(site, request.path_params["key"])
        if found is None:
            raise missions.MissionError("no such set or mission", "error.mission.unknown")
        return found

    def _own(request):
        """The number of the set of an admin's a path names; MissionError for one of the server's own, or none."""
        found = _known(request)
        if found["source"] != "admin":
            raise missions.MissionError("the server makes this set by itself: copy it to change it", "error.mission.built_in")
        return int(found["key"].partition("_")[2])

    def _in(request, number):
        """The mission a path names, checked to be in the set the path names."""
        mission = request.path_params["mission"]
        if mission not in [m["id"] for m in _known(request)["missions"]]:
            raise missions.MissionError("no such set or mission", "error.mission.unknown")
        return mission

    async def api_mission_sets(request):
        """GET: every set, the hidden, the past and the coming too. POST: a new one of the admin's, hidden at first (201)."""
        if request.method == "GET":
            return await threaded(_every, request)

        def make(row, store, body):
            return "admin_%d" % store.make_set(set_values(body), row["who"], cards.load(site.data_dir))
        return await threaded(_change, request, await _json_object(request), make, 201)

    def _every(request):
        """api_mission_sets' GET on its worker thread."""
        _, failed = caller(request, admin=True)
        if failed:
            return failed
        return JSONResponse(dict(views.figures(site), sets=views.admin_sets(site)))

    async def api_mission_set(request):
        """GET: one set. POST: an admin's set changed, the fields sent. DELETE: it and its missions gone."""
        if request.method == "GET":
            return await threaded(_change, request, {}, lambda row, store, body: _known(request)["key"])

        def change(row, store, body):
            store.change_set(_own(request), set_values(body, _known(request)), row["who"], cards.load(site.data_dir))
            return request.path_params["key"]

        def remove(row, store, body):
            store.remove_set(_own(request), row["who"])
            return JSONResponse({"removed": request.path_params["key"]})
        if request.method == "DELETE":
            return await threaded(_change, request, {}, remove)
        return await threaded(_change, request, await _json_object(request), change)

    async def api_mission_set_shown(request):
        """POST {"shown"}: whether the set is in the game."""
        def show(row, store, body):
            store.show(_known(request)["key"], _flag(body, "shown", None), row["who"])
            return request.path_params["key"]
        return await threaded(_change, request, await _json_object(request), show)

    async def api_mission_set_copy(request):
        """POST: a set of the admin's with all this one has, hidden at first (201)."""
        def copy(row, store, body):
            return "admin_%d" % store.copy_set(_known(request)["key"], cat.load(site.data_dir), row["who"],
                                               tables=cards.load(site.data_dir))
        return await threaded(_change, request, {}, copy, 201)

    async def api_set_missions(request):
        """POST: a mission added at the end of an admin's set (201 with the set)."""
        def add(row, store, body):
            store.add_mission(_own(request), mission_values(body), cat.load(site.data_dir), row["who"])
            return request.path_params["key"]
        return await threaded(_change, request, await _json_object(request), add, 201)

    async def api_set_mission(request):
        """POST: a mission made anew as it is sent, in its place. DELETE: it gone from its set."""
        def change(row, store, body):
            store.change_mission(_in(request, _own(request)), mission_values(body), cat.load(site.data_dir), row["who"])
            return request.path_params["key"]

        def remove(row, store, body):
            store.remove_mission(_in(request, _own(request)), row["who"])
            return request.path_params["key"]
        if request.method == "DELETE":
            return await threaded(_change, request, {}, remove)
        return await threaded(_change, request, await _json_object(request), change)

    return [
        Route("/api/v1/missions", api_missions),
        Route("/api/v1/crews/{crew:int}/races", api_crew_races),
        Route("/api/v1/mission_songs", api_mission_songs),
        Route("/api/v1/mission_pictures", api_mission_pictures),
        Route("/api/v1/mission_pictures/{number:int}.png", api_mission_picture),
        Route("/api/v1/mission_sets", api_mission_sets, methods=["GET", "POST"]),
        Route("/api/v1/mission_sets/{key}", api_mission_set, methods=["GET", "POST", "DELETE"]),
        Route("/api/v1/mission_sets/{key}/shown", api_mission_set_shown, methods=["POST"]),
        Route("/api/v1/mission_sets/{key}/copy", api_mission_set_copy, methods=["POST"]),
        Route("/api/v1/mission_sets/{key}/missions", api_set_missions, methods=["POST"]),
        Route("/api/v1/mission_sets/{key}/missions/{mission:int}", api_set_mission, methods=["POST", "DELETE"]),
    ]
