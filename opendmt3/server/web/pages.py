"""The public site: signing in and out, the owner's first account, the language, Home, the rankings, the songs and
a song's charts, the DJ pages, the player's own account, the Download page and the Licenses page, with the files these
pages hand out (a song's picture, the DJ card's pictures, the installer with this server on its end, the site's icon,
robots.txt).

routes(site) gives create_app (app.py) their routes, in the order the route table has always had them.

A handler that reads nothing from the request's body is a plain function: Starlette runs it on a worker thread, so its
queries and its page never run on the event loop the game server shares. One that does (a form, a password check)
reads the body on the loop and hands the rest to a worker thread (work.threaded).
"""

import hmac
import logging
import os
import secrets

from starlette.responses import FileResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route

from opendmt3.server.services import accounts as acc
from opendmt3.server.services import cards
from opendmt3.server.services import catalog as cat
# A leader asking a DJ into their crew from the DJ's page (services/crews.py).
from opendmt3.server.services import crews as crw
from opendmt3.server.services import pictures
from opendmt3.server.services import players as pl
# The Download page's QR code of the players' site, to open it on a phone (as the admin's invite draws its own).
from opendmt3.server.services import qr
from opendmt3.server.services import records as rec
from opendmt3.server.services import tokens as tok
# The game's four patterns of a mode: By song's tabs.
from opendmt3.server import messages
from opendmt3.server.messages import PATTERNS, SONG_SELECT_MODES
# The worker threads a handler hands its work to, its processor time counted (work.py).
from opendmt3.server.web.work import long, threaded
from opendmt3.server.web import control
# The crews' answers the pages show (Home's crew, a DJ's crew, Rankings' CREWS): crew_views.py, the API's too.
from opendmt3.server.web import crew_views, mode_views
# The sign-in providers that serve each door, and what they decide (outside.Refused).
from opendmt3.server.web import oidc_pages, outside
from opendmt3.server.web import strings
# The cookies' names and the helpers the admin pages and the API use too (common.py).
from opendmt3.server.web.common import (ACCOUNT_FIELDS, DB_ERRORS, LANG_COOKIE, LICENCE_FACES,
                                 _accounts_call, admin_side, cookies, _cabinets_for, _card, _check_password, _digits,
                                 _dj, _dj_places, _download, _installer, _licence_texts, _local, _local_path,
                                 _mode_asked, _mode_name, _modes, _month_name, _month_rankings, _new_records,
                                 _week_name, _week_rankings, _levels, _pattern_asked, _podiums,
                                 _not_found, _rankings, _recent, _redirect, _song, _song_number, _songs, _songs_found,
                                 LICENCE_PARTS, _own_licence, set_sign_in)

HERE = os.path.dirname(os.path.abspath(__file__))
# How old a sign-in cookie may be for the sign-out to read which provider it came through (its whole life).
SIGN_OUT_AGE = 30 * 86400
log = logging.getLogger("opendmt3.web")
# Home's lists: the newest plays of each list, and the newest records.
RECENT_SHOWN = 15
RECORDS_SHOWN = 10
# Home's top DJs: the first this many of the first mode's ranking by total.
TOP_SHOWN = 5
# A ranking's table and a chart's board: the first this many rows.
RANKING_SHOWN = 100
# A DJ page's best scores: the first this many.
BESTS_SHOWN = 20


# The changes the account page says it made (?done=), each with its words me.<name>.done, and the section it is in.
DONE = ("dj_name", "password", "card", "picture", "picture_clear", "signout_others", "card_move")
SECTIONS = {"card": "profile", "picture": "profile", "picture_clear": "profile", "dj_name": "account",
            "password": "security", "signout_others": "security", "delete_me": "security", "card_move": "security"}
# Why a picture was refused (?picture=, from its own route: player_pages.py), by the words that say it.
PICTURE_REFUSALS = {"size": "me.picture.size", "kind": "me.picture.kind", "pixels": "me.picture.pixels",
                    "expired": "form.expired"}


def _card_groups(card):
    """A card's number as the member card shows it on My account: the whole of it and the same with all but its end
    hidden, both as the five groups of four a card is read in (the Platinum Crew service's 4 x 5), a space between two
    (the page draws a thin dash there): (whole, hidden)."""
    groups = [card[i:i + 4] for i in range(0, len(card), 4)] or [""]
    hidden = ["\u2022" * len(g) for g in groups[:-1]] + [groups[-1]]
    return " ".join(groups), " ".join(hidden)


def _number(text):
    """A form's number as an int; anything else as it came (the card's check refuses it), None when absent."""
    if text is None or text == "":
        return None
    # ASCII digits alone (common._digits): "²" passes str.isdigit() and fails int().
    return int(text) if _digits(text) and len(text) < 12 else text


def routes(site):
    """The public site's routes for one Site. The handlers are made here as closures over the Site, as they were in
    create_app; _number above needs no Site, so it is a plain function."""

    def _signin_page(request, target, status=200, error=None, login_id="", field=None, banned=None):
        """The sign-in page. Its form carries a token kept in a cookie of its own (strict: only this site's own
        pages send it), so a page of another site cannot sign a visitor in to an account of its choosing. After a
        try that failed, the ID typed stays in its box (never the password). `field` is the field `error` is about
        ("id" or "password"; None: the whole form, said above its key); `banned` a banned account's reason, shown in
        place of the form."""
        # The site's own cookies (common.cookies): the admin site's door keeps its token apart from the players'.
        names = cookies(request)
        token = request.cookies.get(names.signin) or secrets.token_urlsafe(24)
        # The owner's account made a moment ago on the first-run page (its cookie, read once): the page says so and
        # has the ID typed, so what is left is the password.
        made = _made_id(request.cookies.get(names.made)) if not error else None
        response = site.render(request, "signin.html", status=status, user=None, target=target, error=error,
                               field=field, banned=banned, signin_token=token, login_id=login_id or made or "",
                               made=made,
                               # A directory serves this door: its people's names (alice@corp.example, CORP\\alice)
                               # and passwords are longer than an ID's and typed as they are.
                               directory=outside.directories(site, outside.door_of(request)),
                               # The OpenID Connect providers that serve this door, in their order: a key each.
                               providers=[p for p in outside.serving(site, outside.door_of(request))
                                          if p.kind == "oidc"],
                               # Right after a player deleted their own account (the account page sends them here).
                               gone=request.query_params.get("gone") == "1" and not error)
        response.set_cookie(names.signin, token, max_age=3600, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
        if names.made in request.cookies:
            # Said once.
            response.delete_cookie(names.made)
        return response

    def _made_id(text):
        """The ID in the first-run page's cookie when it reads as one (letters and digits, the accounts' length);
        anything else is not shown: the cookie comes back from a browser."""
        return text if text and acc.ID_PATTERN.match(text) else None

    def _no_account():
        """True while the server has no account yet (the owner's first-run page comes first), on a worker thread."""
        return not _accounts_call(site, "has_any")

    def _first_run():
        """Where the first run is for a visit from this PC to the site that asked: this site's own /owner, or the admin
        site's when the admin pages have a site of their own (the owner's account is made there)."""
        if site.admin_address and not site.admin_on_site_port:
            return site.admin_address.rstrip("/") + "/owner"
        return "/owner"

    async def signin(request):
        w = strings.words(site.language(request))
        admin = admin_side(request)
        # Only paths on this site, never another address someone put in a link; the admin site's top is its Status page.
        target = _local_path(request.query_params.get("next"), "/admin/status" if admin else "/")
        # The form read first, on the loop (it comes over the network); everything else on worker threads.
        form = await request.form() if request.method == "POST" else None
        try:
            empty = await threaded(_no_account)
        except DB_ERRORS:
            # No account can be checked: the page says so (503), the ID typed stays, the reason goes to the log.
            log.exception("the sign-in page could not read the accounts")
            typed = form.get("login_id", "").strip() if form is not None else ""
            return await threaded(_signin_page, request, target, 503, w("signin.down"), typed)
        if empty and _local(request):
            return _redirect("/owner" if admin else _first_run())
        if form is None:
            return await threaded(_signin_page, request, target)
        login_id = form.get("login_id", "").strip()
        token = request.cookies.get(cookies(request).signin, "")
        if not token or not hmac.compare_digest(form.get("csrf", ""), token):
            # Not posted from this site's own sign-in page: nobody is signed in, the page asks again.
            return await threaded(_signin_page, request, target, 400, w("form.expired"), login_id)
        # A field left empty (the page's own check stops that first, without scripts it comes here): said under that
        # field, and no guess at any password, so not counted toward the limits.
        if not login_id or not form.get("password", ""):
            return await threaded(_signin_page, request, target, 400,
                                  w("signin.missing.id" if not login_id else "signin.missing.password"), login_id,
                                  "id" if not login_id else "password")
        try:
            row, held = await _check_password(site, request, login_id, form.get("password", ""),
                                              way=outside.door_of(request))
        except DB_ERRORS:
            log.exception("a sign-in could not be checked")
            return await threaded(_signin_page, request, target, 503, w("signin.down"), login_id)
        except outside.Refused as e:
            # A sign-in provider's decision (held for an admin, outside its groups) or a directory not answering,
            # said for the whole form.
            response = await threaded(_signin_page, request, target, e.status, w.error(e.error), login_id)
            if e.retry:
                response.headers["Retry-After"] = str(e.retry)
            return response
        if held:
            response = await threaded(_signin_page, request, target, 429, w(held[0]), login_id)
            # How long the limit holds this address or ID back, in seconds, as every 429 says it.
            response.headers["Retry-After"] = str(held[2])
            return response
        if row is None:
            # A banned account's own password: the player is told why (anyone else gets the one answer for all).
            reason = await long(control.ban_note, site, login_id, form.get("password", ""))
            if reason is not None:
                return await threaded(_signin_page, request, target, 403, w("signin.banned", reason=reason), login_id,
                                      None, reason)
            # One sentence for a wrong ID and a wrong password, under the password (the ID stays typed).
            return await threaded(_signin_page, request, target, 401, w("signin.wrong"), login_id, "password")
        if admin and not row["is_admin"]:
            # The right password of an account without admin rights: told so, after the check (never before it, so the
            # door says nothing of an account to someone who does not know its password), for the whole form.
            return await threaded(_signin_page, request, target, 403, w("admin.signin.rights"), login_id)
        response = _signed_in(request, row, target)
        # The form's token is used up with the sign-in.
        response.delete_cookie(cookies(request).signin)
        return response

    def _signed_in(request, row, target):
        """Go on to `target` signed in as `row` (the sign-in cookie, tied to the account's password and to its round
        of sign-ins, which a sign-out ends). The site's own cookie (common.cookies), of its own kind: the admin site's
        strict (only a request that starts on the admin site carries it), the players' lax (a link from elsewhere to a
        page of theirs arrives signed in)."""
        return set_sign_in(site, request, _redirect(target), row)

    def signin_once(request):
        """The link the launcher on this PC opens (Site.once): signs the player in and shows their page, or the
        page asked for. Only a visit from this PC counts, and each link works once. On the admin site, only a link made
        for it (Site.once(..., admin=True)), for an account with admin rights, which opens the Status page."""
        if not _local(request):
            return _redirect("/signin")
        admin = admin_side(request)
        account_id = site.redeem(request.path_params["token"], admin=admin)
        row = None
        if account_id is not None:
            store = site.accounts()
            try:
                row = store.db.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            finally:
                store.db.close()
        if row is None or row["disabled"] or (admin and not row["is_admin"]):
            return _redirect("/signin")
        # Only paths on this site; the player's own page otherwise (the Status page on the admin site).
        target = _local_path(request.query_params.get("next"), "/admin/status" if admin else "/dj/%d" % row["id"])
        response = _signed_in(request, row, target)
        # The site in the launcher's language.
        if request.query_params.get("lang") in ("en", "ko"):
            response.set_cookie(LANG_COOKIE, request.query_params["lang"], max_age=365 * 86400, samesite="lax")
        return response

    def _end_sign_ins(request):
        """The signed-in account's round of sign-ins ends (signout), on a worker thread."""
        row = site.account(request)
        if row is not None:
            # The cookie is not only dropped by this browser: its round of sign-ins ends, so a copy of it (and the
            # account's other sign-ins on the site) no longer works. The launcher's tokens are not cookies: they stay.
            _accounts_call(site, "end_sign_ins", row["id"])

    async def signout(request):
        form = await request.form()
        if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
            # Not from this site's own page (or from an old one): nothing changes.
            return _redirect("/")
        # A sign-in made through a provider that signs out there too: on to its end-session address after this.
        data = site.signer.unsign(request.cookies.get(cookies(request).session, ""), SIGN_OUT_AGE)
        await threaded(_end_sign_ins, request)
        there = await long(oidc_pages.end_session_address, site, request, data) if data and data.get("p") else None
        response = RedirectResponse(there, status_code=303) if there else _redirect("/signin")
        # This site's own cookie (the round that ended takes the other site's sign-ins of the account with it).
        response.delete_cookie(cookies(request).session)
        return response

    async def owner(request):
        """The first account, made from the server PC while the server has none.

        The page is open (nobody can sign in yet), so its form carries a token of its own: one kept in a
        cookie this page set, which a page of another site can neither read nor send.
        """
        if not _local(request):
            return _redirect("/signin")
        w = strings.words(site.language(request))
        form = await request.form() if request.method == "POST" else None
        if not await threaded(_no_account):
            return _redirect("/signin")
        error, field = None, None
        # What was typed comes back in its fields after a refusal (never the password).
        typed = {"login_id": (form.get("login_id", "") if form is not None else "").strip().upper()[:8],
                 "dj_name": (form.get("dj_name", "") if form is not None else "").strip()[:acc.DJ_NAME_MAX]}
        names = cookies(request)
        token = request.cookies.get(names.owner, "")
        if form is not None:
            if not token or not hmac.compare_digest(form.get("csrf", ""), token):
                error = w("form.expired")
            else:
                try:
                    # Its password is hashed on a worker thread (Site.hashed), as every password is.
                    made = form.get("login_id", "").strip().upper()
                    # The first account only (first=True: refused once any is there, in the account's own
                    # transaction): forms sent at once make one owner.
                    await site.hashed(_accounts_call, site, "create", made, form.get("password", ""),
                                      form.get("dj_name", "").strip() or None, is_admin=True, who="owner", first=True)
                    response = _redirect("/signin")
                    response.delete_cookie(names.owner)
                    # The sign-in page that opens next says the account was made (read once there; strict: only a
                    # request that starts on this site carries it).
                    response.set_cookie(names.made, made, max_age=120, httponly=True, samesite="strict")
                    return response
                except acc.AccountError as e:
                    if getattr(e, "key", "") == "error.account.not_first":
                        # Another form made the first account a moment ago: the first run is over, as for any visit.
                        return _redirect("/signin")
                    error = w.error(e)
                    # The field the refusal is about, under which it is said (errors.py's keys).
                    field = ACCOUNT_FIELDS.get(getattr(e, "key", ""))
        if not token:
            token = secrets.token_urlsafe(24)
        response = await threaded(lambda: site.render(
            request, "owner.html", user=None, error=error, field=field, typed=typed, owner_token=token,
            password_min=acc.PASSWORD_MIN, password_max=acc.PASSWORD_MAX,
            password_pattern="[A-Za-z0-9]{%d,%d}" % (acc.PASSWORD_MIN, acc.PASSWORD_MAX)))
        # Strict: the browser sends it only with requests that start on this site.
        response.set_cookie(names.owner, token, max_age=3600, httponly=True, samesite="strict")
        return response

    async def language(request):
        code = "ko" if request.path_params["code"] == "ko" else "en"
        # Back to the page the switch was on (next=, a path of this site; Home for anything else).
        response = _redirect(_local_path(request.query_params.get("next")))
        response.set_cookie(LANG_COOKIE, code, max_age=365 * 86400, samesite="lax")
        return response

    def licenses(request):
        """openDMT3's own licence, the parts the server and what it hands out are made with and their licences, and
        the fonts the site serves with theirs, read from the files that come with them (open to anyone, as the parts'
        licences ask that whoever receives them can see them; common.py, shared with the API's twin)."""
        return site.render(request, "licenses.html", own=_own_licence(), parts=LICENCE_PARTS, texts=_licence_texts(),
                           licences=LICENCE_FACES)

    async def robots(request):
        """Search engines are asked to leave the whole site alone: every page is for the server's players."""
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    async def favicon(request):
        """The launcher's mark, where browsers look for a site's icon without being told (pages name it with its
        version: base.html)."""
        return FileResponse(os.path.join(HERE, "static", "favicon.ico"), media_type="image/x-icon",
                            headers={"Cache-Control": "public, max-age=86400"})

    def _tab_modes():
        """The modes cleared on this server (the API's `modes`), and those the Rankings page's tabs offer: the three whose
        results the server keeps (STAR, POP, CLUB) and any other mode cleared. A new server's page reads as STAR's empty
        ranking (not one other tab standing unchosen over a line about the stages), and no tab comes or goes with a
        first clear."""
        played = _modes(site)
        return played, sorted(set(played) | set(SONG_SELECT_MODES) | {messages.CLUB})

    def rankings(request):
        played, modes = _tab_modes()
        # Without a mode asked, the first mode played, as the API opens (STAR before any was).
        mode = _mode_asked(request.query_params.get("mode"), played)
        if mode is None:
            mode = _mode_asked(None, played)
        # By total (the default), by the best 30's average, this week's total, or this month's total with the months
        # before it.
        asked = request.query_params.get("by")
        by = asked if asked in ("best30", "week", "month") else "total"
        w = strings.words(site.language(request))
        month, week = None, None
        if by == "month":
            month = _month_rankings(site, mode)
            rows = month["rows"]
            # Each month named in the page's words.
            month["name"] = _month_name(w, month["start"])
            for past in month["past"]:
                past["name"] = _month_name(w, past["start"])
        elif by == "week":
            week = _week_rankings(site, mode)
            rows = week["rows"]
            # The week's first day in the page's words: its date line.
            week["name"] = _week_name(w, week["start"])
        else:
            rows = _rankings(site, mode, by)
        # The table shows the first RANKING_SHOWN rows and says how many there are when it stops short.
        return site.render(request, "rankings.html", kind="mode", mode=mode, modes=[(m, _mode_name(m)) for m in modes],
                           rows=rows, shown=RANKING_SHOWN, by=by, best_of=rec.Records.BEST_OF, month=month, week=week,
                           **_ranking_tabs())

    def _ranking_tabs():
        """What the Rankings page's first row of tabs offers beside the modes: LEVEL once the server has the game's
        table of levels (no card has a level before), and whether the DJ cards' pictures are there to show."""
        tables = cards.load(site.data_dir)
        return {"levels_tab": bool(tables.get("levels")), "pictures": bool(tables.get("icon"))}

    def rankings_levels(request):
        """The ranking by level, then the experience in it (the Platinum Crew service's DJ title ranking): every
        enabled DJ with experience, with their icon, level and the way to the next one."""
        # The modes' tabs beside LEVEL, as every ranking's page offers them.
        _, modes = _tab_modes()
        return site.render(request, "rankings.html", kind="levels", mode=None,
                           modes=[(m, _mode_name(m)) for m in modes], rows=_levels(site), shown=RANKING_SHOWN,
                           by=None, best_of=rec.Records.BEST_OF, month=None, week=None, **_ranking_tabs())

    def rankings_crews(request):
        """The crews by their points (the Platinum Crew service's crew ranking): every crew by all of them, or this
        week's (?by=week: the crews that earned points since its Monday), the reader's own crew marked."""
        # The modes' tabs beside Crews, as every ranking's page offers them.
        _, modes = _tab_modes()
        by = "week" if request.query_params.get("by") == "week" else "total"
        user = site.account(request)
        board = crew_views.ranking(site, by)
        week = None
        if by == "week":
            # The week's first day in the page's words: its date line, as a mode's week has it.
            week = {"start": board["start"], "name": _week_name(strings.words(site.language(request)), board["start"])}
        mine = crew_views.mine(site, user["id"])["crew"]
        return site.render(request, "rankings.html", user=user, kind="crews", mode=None,
                           modes=[(m, _mode_name(m)) for m in modes], rows=board["rows"], shown=RANKING_SHOWN, by=by,
                           best_of=rec.Records.BEST_OF, month=None, week=week,
                           my_crew=mine["crew"] if mine is not None else None, **_ranking_tabs())

    def rankings_songs(request):
        """Each song's podium on one pattern of a mode (the Platinum Crew service's ranking by song): the first three
        DJs of every song cleared on it, the most played song first, narrowed by Find (?q=) as the Songs page is."""
        played, modes = _tab_modes()
        # Without a mode asked, the first mode played, as the API opens (STAR before any was).
        mode = _mode_asked(request.query_params.get("mode"), played)
        if mode is None:
            mode = _mode_asked(None, played)
        pattern = _pattern_asked(request.query_params.get("pattern"), mode)
        if pattern is None:
            pattern = 1
        query = request.query_params.get("q", "").strip()
        # Nothing cleared yet: no podium to read.
        songs = _podiums(site, mode, pattern) if played else []
        return site.render(request, "rankings.html", kind="songs", mode=mode, modes=[(m, _mode_name(m)) for m in modes],
                           rows=_songs_found(songs, query), songs_total=len(songs), query=query, pattern=pattern,
                           patterns=PATTERNS, shown=RANKING_SHOWN, by="songs", best_of=rec.Records.BEST_OF, month=None,
                           week=None, **_ranking_tabs())

    def songs_page(request):
        query = request.query_params.get("q", "").strip()
        # The songs, or CLUB's DJ sets (?kind=sets). Their tab is there once the server knows a set: from the client
        # data, or from a play of one.
        sets = request.query_params.get("kind") == "sets"
        rows = _songs(site, sets)
        # Every one this server has: the filter box counts those it shows out of these. Find narrows them as the API's
        # twin does (common.py).
        return site.render(request, "songs.html", rows=_songs_found(rows, query), query=query, total=len(rows), sets=sets,
                           sets_tab=sets or bool(_songs(site, sets=True)))

    def song_page(request):
        number = _song_number(request)
        song = _song(site, number) if number is not None else None
        if song is None:
            return _not_found(site, request)
        # Each chart's board shows its first RANKING_SHOWN and says how many there are when it stops short.
        return site.render(request, "song.html", song=song, shown=RANKING_SHOWN)

    async def dj_page(request):
        """A DJ's page: GET shows it; POST is its one form, a leader asking this DJ into their crew (Invite to
        {crew}, shown only while the invite would pass), which comes back here with what it did."""
        player = request.path_params["player"]
        form = await request.form() if request.method == "POST" else None
        user = await threaded(site.account, request)
        error = None
        if form is not None and player < 2 ** 63:
            w = strings.words(site.language(request))
            if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
                error = w("form.expired")
            elif form.get("action") == "invite":
                try:
                    await threaded(_dj_invite, user, player, form)
                    return _redirect("/dj/%d?done=invited" % player)
                except crw.CrewError as e:
                    # Refused after all (another leader asked first, the crew filled): said in the toast here.
                    error = w.error(e)
        return await threaded(_dj_shown, request, user, player, error)

    def _dj_invite(user, player, form):
        """The reader's crew (the form's, which they must lead: the service checks it) asks the DJ in, on a worker
        thread. CrewError when refused."""
        crew_id = _number(form.get("crew"))
        store = crw.Crews(site.connect())
        try:
            store.invite(crew_id if isinstance(crew_id, int) else 0, player, user["id"], user["login_id"])
        finally:
            store.db.close()

    def _dj_shown(request, user, player, error=None):
        """The DJ's page on a worker thread, or the page that is not there for nobody (or a disabled account)."""
        dj = _dj(site, player) if player < 2 ** 63 else None
        if dj is None:
            return _not_found(site, request)
        notice = None
        if request.query_params.get("done") == "invited" and not error:
            # The invite just sent, said with the DJ's name.
            notice = strings.words(site.language(request))("crew.done.invited", dj=dj["dj_name"])
        # Where the DJ stands in each mode's ranking by total; the best scores show their first BESTS_SHOWN. Their crew
        # (or, for a leader who may ask them in now, the way to), as their records in the API have it.
        return site.render(request, "dj.html", user=user, dj=dj, places=_dj_places(site, dj["player"]),
                           modes=mode_views.dj_modes(site, dj["player"]),
                           bests_shown=BESTS_SHOWN, club=crew_views.dj_crew(site, dj["player"], user["id"]),
                           notice=notice, error=error)

    def home(request):
        user = site.account(request)
        # The player's own plays and everyone's, the newest RECENT_SHOWN of each with how many there are in all.
        mine, mine_total = _recent(site, user["id"], RECENT_SHOWN)
        everyone, everyone_total = _recent(site, None, RECENT_SHOWN)
        # The first DJs of the mode the Rankings page opens on (the first mode played).
        modes = _modes(site)
        top = {"mode": modes[0], "name": _mode_name(modes[0]),
               "rows": _rankings(site, modes[0])[:TOP_SHOWN]} if modes else None
        # One's own DJ card as the game draws it (Your DJ), and what the game keeps of them.
        # Its number's end on one's own card (the admin's page of a player shows the same end), never the whole number.
        # Beside the card's facts: one's crew (its emblem and name) and the invites waiting, when there are any.
        return site.render(request, "home.html", user=user, card=_card(site, user), card_end=(user["card"] or "")[-4:],
                           club=crew_views.mine(site, user["id"]), cabinets=_cabinets_for(site, user),
                           mine=mine, mine_total=mine_total, everyone=everyone, everyone_total=everyone_total,
                           records=_new_records(site, RECORDS_SHOWN), shown=RECENT_SHOWN, top=top)

    def download(request):
        user = site.account(request)
        # The installer's size, when it was put there and its version (None: no installer to hand out), the address,
        # the file's name, the game port and the players' site, as the API's twin gives them (common.py); the site's
        # address as a QR code too, to open it on a phone.
        shown = _download(site, request)
        return site.render(request, "download.html", user=user, site_qr=qr.svg(shown["site"]), **shown)

    def installer(request):
        """The installer with this server on its end (common._installer, shared with the API's twin), or the page that
        is not there when the server has none."""
        answer = _installer(site, request)
        if answer is None:
            return _not_found(site, request)
        return answer

    def jacket(request):
        """A song's disc picture, read from the server owner's own game files at --catalog (never shipped)."""
        path = cat.jacket_path(site.data_dir, request.path_params["number"])
        if path is None:
            # A picture that is not there: a plain answer, never a page made for it (pictures are not counted).
            return PlainTextResponse("Not Found", status_code=404)
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})

    async def account_page(request):
        """The signed-in player's own account, in three sections: the profile and its decoration (the picture, the DJ
        card the game shows), the account (the ID, the DJ name) and its security (the password, the sign-ins, the API's
        named tokens, deleting the account).

        Each change ends on a redirect back here (the page's form token follows the new sign-in after a new password
        or a sign-out of the others); the current password is counted like a sign-in, so this form cannot be used to
        guess it. The form is read on the loop; every change and the page are made on worker threads.
        """
        w = strings.words(site.language(request))
        form = await request.form() if request.method == "POST" else None
        user = await threaded(site.account, request)
        # A token made just now: shown in this answer only (never in an address or a redirect), with its name. A
        # mistake in the password's form is said under its own field (fields).
        error, made, notice, fields = None, None, None, {}
        if form is not None:
            action = form.get("action")
            if not hmac.compare_digest(form.get("csrf", ""), site.csrf(request)):
                error = w("form.expired")
            elif action in ("token_make", "token_revoke", "card", "dj_name"):
                # A change without a password: made on a worker thread; a done one goes back to the page.
                error, made, notice, back = await threaded(_account_change, w, user, form)
                if back:
                    return _redirect(back)
                if error and action in ("dj_name", "token_make"):
                    # Said under the field it is about: the DJ name's, or the token's name.
                    fields.update({"form": action, "dj_name" if action == "dj_name" else "token_name": error})
                    error = None
            elif action == "signout_others":
                # Every other sign-in on the site ends (a new round of sign-ins), this one comes along to the next.
                fresh = await threaded(_others_out, user)
                return _signed_in(request, fresh, "/account?done=signout_others")
            elif action in ("password", "delete_me", "card_move"):
                # The current password is checked like a sign-in: the same limits, on a worker thread.
                checked, held = await _check_password(site, request, user["login_id"], form.get("current", ""))
                if held:
                    fields["current"] = w(held[0])
                elif checked is None:
                    fields["current"] = w("me.password.wrong")
                elif action == "card_move":
                    # The move to a new card (the Platinum Crew service's card transfer): the old card stops logging
                    # in at once; back on the page with the new card's end said.
                    await threaded(_accounts_call, site, "move_card", user["login_id"], "moved",
                                   who=user["login_id"])
                    return _redirect("/account?done=card_move#member-card")
                elif action == "delete_me":
                    refused = await threaded(_delete_me, w, user)
                    if refused is None:
                        # Gone: nothing is signed in any more; the sign-in page says so.
                        return _redirect("/signin?gone=1")
                    error = refused
                elif form.get("new", "") != form.get("again", ""):
                    fields["again"] = w("me.password.mismatch")
                else:
                    try:
                        await site.hashed(_accounts_call, site, "set_password", user["login_id"], form.get("new", ""),
                                          who=user["login_id"])
                        # Signed in again here with the new password; every other sign-in and token ends.
                        fresh = await threaded(_accounts_call, site, "by_login", user["login_id"])
                        return _signed_in(request, fresh, "/account?done=password")
                    except acc.AccountError as e:
                        fields["new"] = w.error(e)
                # Which form the field's words are for: the password's, or the deletion's own password box.
                fields["form"] = action
        done = request.query_params.get("done")
        if notice is None and done in DONE and not error:
            # A move to a new card says the new card's end (the account's own, read now).
            notice = w("me.%s.done" % done, end=(user["card"] or "")[-4:] if done == "card_move" else "")
        # A picture refused on its own route comes back here with why, as a word of the address.
        refused = request.query_params.get("picture")
        if refused in PICTURE_REFUSALS and not error:
            error = w(PICTURE_REFUSALS[refused], mb=pl.PICTURE_UPLOAD_MOST >> 20)
        return await threaded(_account_shown, request, user, notice, error, made, fields, done)

    def _others_out(user):
        """account_page's sign-out of every other sign-in on a worker thread: the account as it is now."""
        store = site.accounts()
        try:
            store.end_sign_ins(user["id"])
            store._log(user["login_id"], "signed %s out everywhere else" % user["login_id"], user["login_id"])
            return store.by_login(user["login_id"])
        finally:
            store.db.close()

    def _delete_me(w, user):
        """The player's own account deleted (its plays go with it), on a worker thread: None when done, else the
        page's words for why not (the only enabled admin stays)."""
        store = site.accounts()
        try:
            if store.leaves_no_admin(user["login_id"]):
                return w("me.delete.last_admin")
            if user["picture"]:
                # The picture's file goes too (the account's row takes the rest with it).
                pl.Players(store.db).clear_picture(user["login_id"], site.data_dir, who=user["login_id"])
            store.delete(user["login_id"], who=user["login_id"])
            return None
        finally:
            store.db.close()

    def _account_change(w, user, form):
        """account_page's changes that need no password, on a worker thread: (error, the token made, the notice, the
        address to go back to when done)."""
        action = form.get("action")
        store = site.accounts()
        try:
            if action in ("token_make", "token_revoke"):
                tokens = tok.Tokens(store.db)
                try:
                    if action == "token_make":
                        # Logged by the player's ID, as the API's twin logs it by the caller's.
                        row, token = tokens.make(user, form.get("name", ""), form.get("scope", ""),
                                                 who=user["login_id"])
                        return None, {"name": row["name"], "token": token}, None, None
                    # Asked first on the page, in the site's own dialog.
                    name = tokens.revoke(user, form.get("id", ""), who=user["login_id"])
                    return None, None, w("me.tokens.revoked", name=name), None
                except tok.TokenError as e:
                    return w.error(e), None, None, None
            if action == "card":
                try:
                    # The choices as the form sends them (a radio button's number); a box left alone sends none.
                    store.set_card(user["login_id"], cards.load(site.data_dir), icon=_number(form.get("icon")),
                                   plate=_number(form.get("plate")), pattern=_number(form.get("pattern")),
                                   comment=form.get("comment", ""), skin=_number(form.get("skin")),
                                   who=user["login_id"])
                    return None, None, None, "/account?done=card"
                except cards.CardError as e:
                    return w.error(e), None, None, None
            try:
                store.set_dj_name(user["login_id"], form.get("dj_name", "").strip(), who=user["login_id"])
                return None, None, None, "/account?done=dj_name"
            except acc.AccountError as e:
                return w.error(e), None, None, None
        finally:
            store.db.close()

    def _account_shown(request, user, notice, error, made, fields, done):
        """The account page itself, on a worker thread: the player's named tokens, newest first (names, scopes and
        times, never the tokens), the DJ card and the choices, and the section each notice belongs to."""
        store = site.accounts()
        try:
            listed = tok.Tokens(store.db).all(user["id"])
            # The account as it is now (the request's row may be from before a change on this very request).
            fresh = store.by_login(user["login_id"]) or user
        finally:
            store.db.close()
        # Where the page opens: the section of what was just done or refused.
        action = fields.get("form") or (done if done in DONE else None)
        opened = SECTIONS.get(action, "security" if made or fields else "profile")
        from opendmt3.server.web import signin_pages
        ways_said = strings.words(site.language(request))("ways.refused") if request.query_params.get("ways") else None
        return site.render(request, "account.html", user=user, me=fresh, notice=notice, error=error,
                           card_groups=_card_groups(fresh["card"] or ""),
                           ways=signin_pages.ways_view(site, fresh), ways_said=ways_said,
                           ways_open=request.query_params.get("open"),
                           card=_card(site, fresh), choices=cards.load(site.data_dir), comment_max=cards.COMMENT_MAX,
                           password_min=acc.PASSWORD_MIN, password_max=acc.PASSWORD_MAX, dj_max=acc.DJ_NAME_MAX,
                           tokens=listed, made=made, token_name_max=tok.NAME_MAX, tokens_most=tok.MOST,
                           fields=fields, opened=opened, picture_mb=pl.PICTURE_UPLOAD_MOST >> 20,
                           picture_size=pl.PICTURE_SIZE, pictures_taken=pictures.available())

    def card_picture(request):
        """A picture of the DJ card's choices, read from the server owner's own game files at --catalog."""
        path = cards.picture(site.data_dir, request.path_params["kind"], request.path_params["number"])
        if path is None:
            # A picture that is not there: a plain answer, never a page made for it (pictures are not counted).
            return PlainTextResponse("Not Found", status_code=404)
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})

    # The route table's first run, in its order: create_app puts the admin pages' routes right after it.
    return [
        Route("/signin", signin, methods=["GET", "POST"]),
        Route("/signin/once/{token}", signin_once),
        Route("/signout", signout, methods=["POST"]),
        Route("/owner", owner, methods=["GET", "POST"]),
        Route("/lang/{code}", language),
        Route("/", home),
        Route("/rankings", rankings),
        Route("/rankings/levels", rankings_levels),
        Route("/rankings/songs", rankings_songs),
        Route("/rankings/crews", rankings_crews),
        Route("/songs", songs_page),
        Route("/songs/{number:int}", song_page),
        Route("/jackets/{number:int}.png", jacket),
        Route("/cards/{kind}/{number:int}.png", card_picture),
        Route("/dj/{player:int}", dj_page, methods=["GET", "POST"]),
        Route("/account", account_page, methods=["GET", "POST"]),
        Route("/download", download),
        Route("/download/windows", installer),
        Route("/licenses", licenses),
        Route("/robots.txt", robots),
        Route("/favicon.ico", favicon),
    ]
