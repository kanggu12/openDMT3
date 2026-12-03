"""The players' crews (the Platinum Crew service's CREW menu) on the players' site: /crews, a player's way into a crew
while they are in none (the invites waiting for them, making a crew, the first crews by their points), and
/crews/{crew}, a crew's page (its head and its members for everyone; an invited player's answer; a member's leaving;
the leader's invites, name, emblem and disbanding). The crews' ranking is a view of Rankings (pages.py).

Every change is a form posted to the page it is on. Done, it ends on a redirect back to its page with what it did
(?done=, said in the toast, the names in it read from the database by number: never words taken from an address);
refused, the page again with why (under the field it is about, else in the toast). The API's twins are api_crews.py;
pages and calls show the same answers (crew_views.py).

routes(site) gives create_app (app.py) their routes for the players' site and for the one port that serves
everything; the admin site has crew pages of its own (crew_admin.py) with an admin's powers over any crew. Here every
change is the signed-in player's own: a leader's right is checked by the service inside the change's transaction.

As everywhere on the site, a handler without a body is a plain function (Starlette runs it on a worker thread), and
one with a form reads it on the loop and hands the rest to a worker thread.
"""

import hmac

from starlette.routing import Route

from opendmt3.server.services import accounts as acc
from opendmt3.server.services import cards
from opendmt3.server.services import crews as crw
from opendmt3.server.web import crew_views as views
from opendmt3.server.web import strings
# The page that is not there and the redirect every form ends on (common.py).
from opendmt3.server.web.common import _not_found, _redirect, not_found
# A form's number read as the Account page reads one (a radio button's, a hidden field's).
from opendmt3.server.web.pages import _number
from opendmt3.server.web.mode_views import songs_there
# The worker threads a handler hands its work to, its processor time counted (work.py).
from opendmt3.server.web.work import threaded

# What a change just did, said by the page it comes back to (?done=), each with its words crew.done.<name>: a crew's
# page says these, the CREW page (the player in no crew any more, or never in this one) the others.
CREW_DONE = ("made", "joined", "invited", "cancelled", "leader", "removed", "renamed", "emblem")
CREWS_DONE = ("declined", "left", "disbanded")
# The changes whose toast names a DJ (?player=, read by number); the others name the crew, or nothing (the emblem).
NAMES_A_DJ = ("invited", "cancelled", "leader", "removed")
# The changes about one DJ (the form names them by their account number).
ABOUT_A_DJ = ("invite", "cancel", "leader", "remove")
# A new name's refusals, said under the name's field; any other refusal of a rename (a member's) in the toast.
NAME_REFUSALS = ("error.crew.name", "error.crew.taken")
# The first crews by their points beside the form that makes one.
TOP_SHOWN = views.TOP_SHOWN
# A leader's find takes words of a DJ name: as many as a DJ name holds.
FIND_MOST = acc.DJ_NAME_MAX
# The largest number a path may name: SQLite's numbers stop below 2**63, so a larger one names nothing.
NUMBER_END = 2 ** 63


def _whole(text):
    """A form's number that names a crew or a DJ (an int), or None when it is no such number."""
    number = _number(text)
    return number if isinstance(number, int) else None


def routes(site):
    """The CREW page and a crew's page, for one Site."""

    # ------------------------------------------------------------------------------------- CREW, in no crew

    async def crews_page(request):
        """CREW: GET shows a player in no crew the invites waiting for them, the form that makes a crew and the first
        crews (one in a crew goes on to their crew's page); POST makes a crew, or answers an invite (Accept, Decline)."""
        w = strings.words(site.language(request))
        form = await request.form() if request.method == "POST" else None
        user = await threaded(site.account, request)
        error, wrong, typed = None, None, ""
        if form is not None:
            if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
                error = w("form.expired")
            else:
                action = form.get("action", "")
                try:
                    back = await threaded(_crews_change, user, action, form)
                    return _redirect(back)
                except crw.CrewError as e:
                    if action == "make":
                        # The name's refusal under its field, the name as typed kept in it.
                        wrong, typed = w.error(e), form.get("name", "")
                    else:
                        error = w.error(e)
        return await threaded(_crews_shown, request, user, error, wrong, typed)

    def _crews_change(user, action, form):
        """A change of the CREW page on a worker thread: where to go once it is made. CrewError when refused."""
        store = crw.Crews(site.connect())
        try:
            if action == "make":
                # A new crew, led by the player; their own crew's page says it was made.
                crew_id = store.make(user["id"], form.get("name", ""), user["login_id"])
                return "/crews/%d?done=made" % crew_id
            crew_id = _whole(form.get("crew"))
            if action == "join" and crew_id is not None:
                store.join(crew_id, user["id"], user["login_id"])
                return "/crews/%d?done=joined" % crew_id
            if action == "decline" and crew_id is not None:
                # That crew cannot ask again for a while; the page says whose invite went.
                store.decline(crew_id, user["id"], user["login_id"])
                return "/crews?done=declined&crew=%d" % crew_id
            if action in ("join", "decline"):
                # A crew's number the form does not have (a page edited by hand): no such crew.
                raise crw.CrewError("no crew %s" % form.get("crew", ""), "error.crew.unknown",
                                    crew=form.get("crew", ""))
        finally:
            store.db.close()
        # An action this page does not have: nothing changes.
        return "/crews"

    def _crews_shown(request, user, error=None, wrong=None, typed=""):
        """The CREW page on a worker thread, or a player's own crew's page (a player in a crew has no way into
        another): there with a refusal said, else by a redirect."""
        mine = views.mine(site, user["id"])["crew"]
        if mine is not None:
            if error:
                return _crew_shown(request, user, mine["crew"], error=error)
            return _redirect("/crews/%d" % mine["crew"])
        w = strings.words(site.language(request))
        notice = None
        done = request.query_params.get("done")
        if done in CREWS_DONE and not error:
            # The crew it was about, by its number (a disbanded one by its last line in the change log).
            name = views.crew_name(site, _whole(request.query_params.get("crew")) or 0)
            notice = w("crew.done." + done, crew=name) if name is not None else None
        return site.render(request, "crews.html", user=user, notice=notice, error=error, wrong=wrong, typed=typed,
                           invites=views.invites(site, user["id"]),
                           top=views.ranking(site, "total")["rows"][:TOP_SHOWN], name_max=crw.NAME_MOST)

    # ------------------------------------------------------------------------------------------ a crew

    async def crew_page(request):
        """A crew's page: GET shows it as the reader stands with it (everyone, an invited player, a member, its
        leader); POST makes one change of the reader's own (asked first in the site's dialog where it takes something
        away) and comes back with what it did."""
        crew_id = request.path_params["crew"]
        if crew_id >= NUMBER_END:
            # Past every number the database holds: no crew has it.
            return await not_found(site, request)
        w = strings.words(site.language(request))
        form = await request.form() if request.method == "POST" else None
        user = await threaded(site.account, request)
        error, renamed = None, None
        if form is not None:
            if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
                error = w("form.expired")
            else:
                action = form.get("action", "")
                try:
                    back = await threaded(_crew_change, user, crew_id, action, form)
                    return _redirect(back)
                except (crw.CrewError, cards.CardError) as e:
                    if action == "rename" and getattr(e, "key", "") in NAME_REFUSALS:
                        # The name's own refusal under its field (the leader's), with the name as typed.
                        renamed = {"wrong": w.error(e), "typed": form.get("name", "")}
                    else:
                        error = w.error(e)
        return await threaded(_crew_shown, request, user, crew_id, error, renamed)

    def _crew_change(user, crew_id, action, form):
        """A change of a crew's page on a worker thread: where to go once it is made. CrewError (CardError for an
        emblem without a picture) when refused."""
        me, who = user["id"], user["login_id"]
        player = _whole(form.get("player"))
        if action in ABOUT_A_DJ and player is None:
            # A DJ's number the form does not have (a page edited by hand): no such DJ.
            raise crw.CrewError("no DJ %s" % form.get("player", ""), "error.crew.no_player",
                                player=form.get("player", ""))
        store = crw.Crews(site.connect())
        try:
            back = "/crews/%d" % crew_id
            if action == "join":
                store.join(crew_id, me, who)
                return back + "?done=joined"
            if action == "decline":
                store.decline(crew_id, me, who)
                return "/crews?done=declined&crew=%d" % crew_id
            if action == "leave":
                # This crew only: a page made before the player moved to another never takes them out of that one.
                store.leave(me, who, crew_id=crew_id)
                return "/crews?done=left&crew=%d" % crew_id
            # The leader's changes: the service checks they lead it, inside each change's transaction.
            # Inviting is the members' sheet's (its band's search, its last rows): back there.
            if action == "invite":
                store.invite(crew_id, player, me, who)
                return back + "?done=invited&player=%d#members" % player
            if action == "cancel":
                store.cancel(crew_id, player, who, leader=me)
                return back + "?done=cancelled&player=%d#members" % player
            if action == "leader":
                store.hand_over(crew_id, player, who, leader=me)
                return back + "?done=leader&player=%d" % player
            if action == "remove":
                store.remove(crew_id, player, who, leader=me)
                return back + "?done=removed&player=%d#members" % player
            if action == "rename":
                store.rename(crew_id, form.get("name", ""), who, leader=me)
                return back + "?done=renamed"
            if action == "emblem":
                # The choices as the form sends them (a radio button's number; a group left alone sends none).
                store.set_emblem(crew_id, _number(form.get("plate")), _number(form.get("pattern")),
                                 cards.load(site.data_dir), who, leader=me)
                return back + "?done=emblem#emblem"
            if action == "disband":
                store.disband(crew_id, who, leader=me)
                return "/crews?done=disbanded&crew=%d" % crew_id
        finally:
            store.db.close()
        # An action this page does not have: nothing changes.
        return back

    def _crew_shown(request, user, crew_id, error=None, renamed=None):
        """A crew's page on a worker thread, or the page that is not there for a number no crew has."""
        crew = views.state(site, crew_id, viewer=user)
        if crew is None:
            return _not_found(site, request)
        w = strings.words(site.language(request))
        leads = crew["you"]["role"] == crw.LEADER
        notice = None
        done = request.query_params.get("done")
        if done in CREW_DONE and not error:
            # The DJ a change was about, by number; the crew by its name now.
            if done in NAMES_A_DJ:
                name = views.dj_name(site, _whole(request.query_params.get("player")) or 0)
                notice = w("crew.done." + done, dj=name) if name is not None else None
            else:
                notice = w("crew.done." + done, crew=crew["name"])
        # A leader's find (GET ?find=): the DJs whose name has the words, each with why the crew cannot ask them now.
        find = request.query_params.get("find", "").strip()[:FIND_MOST] if leads else ""
        tables = cards.load(site.data_dir)
        return site.render(request, "crew.html", user=user, crew=crew, leads=leads, notice=notice, error=error,
                           renamed=renamed, find=find, found=views.find(site, find, crew_id) if find else None,
                           choices=tables, pictures=bool(tables.get("icon")), name_max=crw.NAME_MOST,
                           find_most=FIND_MOST, jackets=songs_there(site)["jackets"])

    return [
        Route("/crews", crews_page, methods=["GET", "POST"]),
        Route("/crews/{crew:int}", crew_page, methods=["GET", "POST"]),
    ]
