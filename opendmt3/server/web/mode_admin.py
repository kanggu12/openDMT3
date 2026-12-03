"""The admin's missions (the admin site's CREWS, its second view): /admin/crews/missions, every set of CREW CHALLENGE's
missions, the server's own and the admins', each with a switch that has it in the game; a new set
(/admin/crews/missions/new); one set (/admin/crews/missions/{key}), one of the server's own to be looked at and copied, an
admin's to be changed, with its missions; and the form that makes or changes a mission (/new and /{mission} under its set):
its three stages, what it needs and what it earns.

A form is posted to its own page. One that makes or takes away something goes on to the page that shows what is there then,
which says what was done (?done=); one that is refused shows the page again with what was typed, what was wrong where it is
about (FIELDS). The API's twins are api_modes.py; both show what mode_views.py makes and change what services/missions.py
keeps.

routes(site) gives create_app (app.py) their routes beside the crews' (crew_admin.py).
"""

import datetime
import hmac
import time
from urllib.parse import quote

from starlette.datastructures import FormData
from starlette.routing import Route

from opendmt3.server import crew_messages as cm
from opendmt3.server.services import cards, mission_sets, missions, players
from opendmt3.server.services import catalog as cat
from opendmt3.server.web import mode_views as views
from opendmt3.server.web import strings
from opendmt3.server.web.api_modes import mission_values
from opendmt3.server.web.common import _not_found, _redirect, not_found
from opendmt3.server.web.crew_pages import _whole
from opendmt3.server.web.work import threaded

LIST = "/admin/crews/missions"
# Where each refusal is said on its form: the field or the part it is about; any other in the toast.
FIELDS = {"error.mission.title": "title", "error.mission.words": "words", "error.mission.level": "level",
          "error.mission.dates": "dates", "error.mission.stages": "stages", "error.mission.song": "stages",
          "error.mission.effect": "stages", "error.mission.needs": "needs", "error.mission.needs_count": "needs",
          "error.mission.earns": "earns", "error.mission.people": "people"}
FLAGS = ("all_combo", "perfect")
# The number each thing a mission may need starts with on the form, once it is picked.
NEED_STARTS = {"score": 600000, "combo": 100, "max_least": 300, "cool_most": 50, "good_most": 30, "miss_most": 20,
               "break_most": 20}
# The effects of each kind together, as the form has them: one of a kind at most.
EFFECTS = tuple(tuple(views.EFFECT_NAMES[number] for number in kind) for kind in mission_sets.EFFECT_KINDS)
# A new set's and a new mission's form before anything is typed.
NEW_SET = {"kind": "challenge", "title": "", "words": "", "level": 1, "picture": 1, "first_day": "", "last_day": ""}
NEW_MISSION = {"title": "", "stages": [{"song": None, "pattern": 1, "effects": []} for _ in range(3)],
               "needs": {"score": 600000}, "first": {"max_points": 500, "crew_points": 20},
               "again": {"max_points": 100, "crew_points": 5}, "people": 3}


def _moment(text, days=0):
    """The first moment of a day a date field sends (2026-12-31), or of the day `days` after it, on the server's clock; None
    for anything that is no date."""
    try:
        day = datetime.date.fromisoformat((text or "").strip()) + datetime.timedelta(days=days)
        return int(time.mktime(day.timetuple()))
    except (ValueError, OverflowError):
        return None


def _day(moment):
    """The day of a moment on the server's clock, as a date field and the pages have it."""
    return datetime.date.fromtimestamp(moment).isoformat()


def _set_typed(form):
    """A set's form as it was sent: what the page shows again when it is refused."""
    return {name: form.get(name, "") for name in NEW_SET}


def _set_values(typed, kind, known=NEW_SET):
    """The set's values of its form, as the service takes them. The form of crew missions has no level and no picture: theirs
    are as they were (`known`: the set before it, or a new one's)."""
    own = known if kind == cm.CREW_MISSION else typed
    return {"kind": kind, "title": typed["title"], "words": typed["words"], "level": own["level"],
            "picture": own["picture"] or 1, "starts": _moment(typed["first_day"]), "ends": _moment(typed["last_day"], 1)}


def _mission_typed(form):
    """A mission's form as it was sent, in a mission's own shape: what the service reads and what the page shows again."""
    needs = {name: True if name in FLAGS else form.get("least_" + name, "")
             for name in views.NEEDS_ORDER if form.get("need_" + name)}
    return {"title": form.get("title", ""), "needs": needs, "people": form.get("people"),
            "stages": [{"song": _whole(form.get("song_%d" % n)), "pattern": _whole(form.get("pattern_%d" % n)) or 1,
                        "effects": form.getlist("effect_%d" % n)} for n in (1, 2, 3)],
            **{when: {"max_points": form.get(when + "_max", ""), "crew_points": form.get(when + "_crew", "")}
               for when in ("first", "again")}}


def _state(each, now):
    """Why a set is not in the game whatever its switch says: (its words' key, a moment) or None."""
    if each["kind"] == "special" and each["ends"] <= now:
        return "over", each["ends"]
    if not each["missions"]:
        return "empty", None
    if not any(mission["playable"] for mission in each["missions"]):
        return "songs", None
    if each["kind"] == "special" and now < each["starts"]:
        return "coming", each["starts"]
    # Shown, and the game's list of crew missions full before its last.
    return ("room", None) if each["shown"] and any(m["playable"] and not m["playing"] for m in each["missions"]) else None


def _why(w, state):
    """A state (_state) in the words of its mark."""
    return w("admin.missions.state." + state[0], when=_day(state[1]) if state[1] else "")


def routes(site):
    """The admin's mission pages, for one Site."""

    async def _opened(request):
        """What every page here does first: its form (None on a GET), and the signed-in admin (None: the page that is not
        there)."""
        form = await request.form() if request.method == "POST" else None
        if form is not None:
            # Every field of these forms is text: a file sent in its place is not there.
            form = FormData([(name, value) for name, value in form.multi_items() if isinstance(value, str)])
        user = await threaded(site.account, request)
        return form, user if user["is_admin"] else None

    def _store():
        return missions.Missions(site.connect())

    def _expired(request, form):
        """The refusal of a form this session did not make, or None."""
        if hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
            return None
        return strings.words(site.language(request))("form.expired")

    def _done(request):
        """What the address says was just done, worded with the names it carries; None for anything else."""
        done, w = request.query_params.get("done", ""), strings.words(site.language(request))
        if done not in ("made", "copied", "saved", "removed", "mission", "mission_removed"):
            return None
        name = request.query_params.get("name", "")[:missions.TITLE_MOST]
        return w("admin.missions.done." + done, set=name, mission=name)

    def _switched(w, key, shown, title):
        """What a set's switch did, in words: shown, it is in the game, or why it is not yet."""
        if not shown:
            return w("admin.missions.done.hidden", set=title)
        found = views.admin_set(site, key)
        # One of the server's own that the song list has no charts for now (switched on from a page still open) is not there.
        state = _state(found, time.time()) if found else ("songs", None)
        if state is None or state[0] == "room":
            # A list of crew missions that is full has no room for all of a set's, but it may have some.
            return w("admin.missions.done.shown", set=title)
        return w("admin.missions.done.ready", set=title, why=_why(w, state))

    def _to(address, done, name):
        return _redirect("%s?done=%s&name=%s" % (address, done, quote(name)))

    # ------------------------------------------------------------------------------------------ every set

    async def admin_missions(request):
        """Every set; a switch pressed shows a set in the game or hides it."""
        form, user = await _opened(request)
        if user is None:
            return await not_found(site, request)
        return await threaded(_every, request, user, form)

    def _every(request, user, form):
        w = strings.words(site.language(request))
        notice, error = _done(request), form is not None and _expired(request, form)
        if form is not None and not error:
            store = _store()
            try:
                shown = form.get("action") == "show"
                notice = _switched(w, form.get("key", ""), shown, store.show(form.get("key", ""), shown, user["login_id"]))
            except missions.MissionError as e:
                error = w.error(e)
            finally:
                store.db.close()
        now = time.time()
        sets = [dict(each, state=_state(each, now)) for each in views.admin_sets(site, now)]
        return site.render(request, "admin_missions.html", user=user, sets=sets, figures=views.figures(site),
                           notice=notice, error=error or None, **views.songs_there(site))

    # --------------------------------------------------------------------------------------------- one set

    async def admin_set_new(request):
        """A new set's form; made, its own page."""
        form, user = await _opened(request)
        if user is None:
            return await not_found(site, request)
        return await threaded(_new_set, request, user, form)

    def _new_set(request, user, form):
        w = strings.words(site.language(request))
        typed, fields, error = dict(NEW_SET), {}, None
        if form is not None:
            typed, error = _set_typed(form), _expired(request, form)
            if not error:
                store = _store()
                try:
                    number = store.make_set(_set_values(typed, views.KINDS.get(typed["kind"])), user["login_id"],
                                            cards.load(site.data_dir))
                    return _to("%s/admin_%d" % (LIST, number), "made", typed["title"].strip())
                except missions.MissionError as e:
                    fields, error = _said(w, e)
                finally:
                    store.db.close()
        return site.render(request, "admin_mission_set_new.html", user=user, typed=typed, fields=fields, error=error,
                           **views.songs_there(site), **_limits())

    def _said(w, e):
        """A refusal's words where its form says them: ({the field: them}, None), or ({}, them) for the toast."""
        field = FIELDS.get(e.key)
        return ({field: w.error(e)}, None) if field else ({}, w.error(e))

    def _limits():
        return {"title_most": missions.TITLE_MOST, "words_most": missions.LINE_MOST * missions.LINES,
                "level_most": players.LEVEL_MOST, "pictures": missions.pictures(cards.load(site.data_dir))}

    async def admin_set(request):
        """One set; its form saves it, its keys show it or hide it, copy it, and take it or one of its missions away."""
        form, user = await _opened(request)
        if user is None:
            return await not_found(site, request)
        return await threaded(_one_set, request, user, form)

    def _one_set(request, user, form):
        w, key = strings.words(site.language(request)), request.path_params["key"]
        found = views.admin_set(site, key)
        if found is None:
            return _not_found(site, request)
        typed, fields, notice, error = None, {}, _done(request), None
        if form is not None:
            error, action, who = _expired(request, form), form.get("action", ""), user["login_id"]
            number = int(key.partition("_")[2]) if found["source"] == "admin" else None
            store = _store()
            try:
                if error:
                    pass
                elif action in ("show", "hide"):
                    notice = _switched(w, key, action == "show", store.show(key, action == "show", who))
                elif action == "copy":
                    copied = store.copy_set(key, cat.load(site.data_dir), who, tables=cards.load(site.data_dir))
                    return _to("%s/admin_%d" % (LIST, copied), "copied", found["title"])
                elif number is not None and action == "save":
                    typed = _set_typed(form)
                    store.change_set(number, _set_values(typed, views.KINDS[found["kind"]], found), who,
                                     cards.load(site.data_dir))
                    notice, typed = w("admin.missions.done.saved", set=typed["title"].strip()), None
                elif number is not None and action == "remove":
                    store.remove_set(number, who)
                    return _to(LIST, "removed", found["title"])
                elif number is not None and action == "remove_mission":
                    mission = _whole(form.get("mission"))
                    if mission in [m["id"] for m in found["missions"]]:
                        store.remove_mission(mission, who)
                        notice = w("admin.missions.done.mission_removed")
                    else:
                        # Changed (a mission under a number of its own since) or removed by another page meanwhile.
                        error = w("admin.missions.gone")
            except missions.MissionError as e:
                fields, error = _said(w, e)
            finally:
                store.db.close()
            # As it is now; gone when another admin took it away the moment before.
            found = views.admin_set(site, key)
            if found is None:
                return _not_found(site, request)
        if typed is None:
            typed = dict({name: found[name] for name in ("title", "words", "level", "picture")}, **{
                name: _day(at) if at is not None else ""
                for name, at in (("first_day", found["starts"]), ("last_day", found["ends"] and found["ends"] - 1))})
        return site.render(request, "admin_mission_set.html", user=user, set=dict(found, state=_state(found, time.time())),
                           typed=typed, fields=fields, notice=notice, error=error,
                           missions_most=missions.missions_most(views.KINDS[found["kind"]]), **views.songs_there(site),
                           **_limits())

    # ----------------------------------------------------------------------------------------- one mission

    async def admin_mission(request):
        """A mission's form: a new one for its set, or one of the set to change."""
        form, user = await _opened(request)
        if user is None:
            return await not_found(site, request)
        return await threaded(_one_mission, request, user, form)

    def _one_mission(request, user, form):
        w, key = strings.words(site.language(request)), request.path_params["key"]
        found, mission = views.admin_set(site, key), request.path_params.get("mission")
        known = None
        if found is not None and mission is not None:
            known = next((m for m in found["missions"] if m["id"] == mission), None)
        if found is None or found["source"] != "admin" or (mission is not None and known is None and form is None):
            return _not_found(site, request)
        typed, fields, error = known or NEW_MISSION, {}, None
        if form is not None:
            typed, error = _mission_typed(form), _expired(request, form)
            if not error and mission is not None and known is None:
                # Changed or removed by another page since this form was opened: what was typed stays, to be added as a new
                # one (the form goes to the set's new mission from here).
                error = w("admin.mission.gone")
            if not error:
                store, songs = _store(), cat.load(site.data_dir)
                try:
                    if known is None:
                        store.add_mission(int(key.partition("_")[2]), mission_values(typed), songs, user["login_id"])
                    else:
                        store.change_mission(mission, mission_values(typed), songs, user["login_id"])
                    return _to("%s/%s" % (LIST, key), "mission", typed["title"].strip())
                except missions.MissionError as e:
                    fields, error = _said(w, e)
                finally:
                    store.db.close()
        charts = views.charts(site)
        # The patterns POP has charts of at all: its last ones may have none.
        patterns = max([n for song in charts for n, level in enumerate(song["levels"], 1) if level] + [1])
        return site.render(request, "admin_mission.html", user=user, set=found, mission=known, typed=typed, fields=fields,
                           error=error, songs=charts, patterns=patterns, song_of={song["song"]: song for song in charts},
                           effect_kinds=EFFECTS, needs_most=mission_sets.NEEDS, need_starts=NEED_STARTS, flags=FLAGS,
                           title_most=missions.TITLE_MOST, points_most=missions.POINTS_MOST, crew_points_most=missions.CREW_POINTS_MOST,
                           people_most=missions.PEOPLE_MOST, crew_needs_most=missions.CREW_NEEDS_MOST,
                           **views.songs_there(site))

    return [
        Route(LIST, admin_missions, methods=["GET", "POST"]),
        Route(LIST + "/new", admin_set_new, methods=["GET", "POST"]),
        Route(LIST + "/{key}", admin_set, methods=["GET", "POST"]),
        Route(LIST + "/{key}/new", admin_mission, methods=["GET", "POST"]),
        Route(LIST + "/{key}/{mission:int}", admin_mission, methods=["GET", "POST"]),
    ]
