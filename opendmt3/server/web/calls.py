"""The API's calls in one table: every route under /api/v1, with who may make it, what it takes, the main fields of its
answer (or the file it gives) and its own errors. The OpenAPI document (GET /api/v1/openapi.json, openapi() below) is
made from this table, and tests/server/test_api.py reads it too, beside the routes api.py serves and the guide docs/api.md:
each call must be all three, with the same who, the same parameters and the same errors, so none can drift from the
others. docs/api.md stays written by hand for people; this table is for programs.

Paths are written as the guide writes them ({name} for a part of the path, without Starlette's converters); a call's
area is the guide's heading it sits under. Only the standard library: the tests read it without the web libraries.
"""

import re

# Who may make a call, as the guide's Who column says it: without a token, with any account's, with an admin's.
WHO = ("anyone", "signed in", "admin")
# JSON's types, the only ones a parameter or a field has here ("null" for a field that may be, or always is, null).
TYPES = ("string", "integer", "boolean", "array", "object", "number", "null")


class Param:
    """A value a call takes: its name, where it goes (path, query or body), its JSON type, what it is, whether the call
    needs it, and the only values it takes (enum)."""

    def __init__(self, name, where, type, doc, required=False, enum=None):
        self.name, self.where, self.type, self.doc = name, where, type, doc
        # A part of the path is always there; a query's or a body's field when the call says so.
        self.required = required or where == "path"
        self.enum = list(enum) if enum else None


def path(name, type, doc, enum=None):
    """A part of the call's path."""
    return Param(name, "path", type, doc, enum=enum)


def query(name, type, doc, enum=None):
    """A value of the call's query (?name=...), never needed."""
    return Param(name, "query", type, doc, enum=enum)


def body(name, type, doc, required=False, enum=None):
    """A field of the call's JSON body."""
    return Param(name, "body", type, doc, required, enum)


class Call:
    """One route of the API: its method and path, who may make it, the guide's heading it sits under (area), what it
    does (summary), what it takes (params), its answer's main fields ({name: type}; a name ending in ? is only in some
    answers; a type may be "integer|null"), or the file it gives instead (files: its content type), the body it takes
    as a file (upload: its content type), its status when it works, and its own errors [(status, code)]."""

    def __init__(self, method, route, who, area, summary, params=(), answer=None, files=None, upload=None, status=200,
                 errors=(), body_needed=None):
        self.method, self.path, self.who, self.area, self.summary = method, route, who, area, summary
        self.params, self.answer, self.files, self.upload = list(params), dict(answer or {}), files, upload
        self.status, self.errors = status, list(errors)
        # Whether the call needs a body at all: a file to upload does, a JSON body when a field is needed; a call that
        # also works without one (the song list's import reads the game folder again) says False.
        self.body_needed = body_needed

    def where(self, place):
        """The call's parameters of one place (path, query or body), in the table's order."""
        return [p for p in self.params if p.where == place]

    @property
    def name(self):
        """The call's operationId: its method and its path after /api/v1/, in words joined by underscores."""
        return "%s_%s" % (self.method.lower(), "_".join(re.findall(r"[a-z0-9]+", self.path[len(BASE):].lower())))


# Where every call of the table is.
BASE = "/api/v1/"
# The guide's headings under Calls, in its order: each call's area is one of them.
AREAS = ("The server, signing in and out", "Your account", "Records", "Crews", "Missions", "Downloads", "The admin's players",
         "The admin's sign-in", "The admin's cabinets, status, notice and logs", "The admin's backups")
SERVER, ACCOUNT, RECORDS, CREWS, MISSIONS, DOWNLOADS, PLAYERS, SIGN_IN, ADMIN, BACKUPS = AREAS

# What an account is, as GET /api/v1/me gives it and many changes answer it.
ACCOUNT_FIELDS = {"login_id": "string", "dj_name": "string", "card": "string", "card_since": "integer|null",
                  "is_admin": "boolean", "player": "integer", "dj_card": "object", "crew": "object|null",
                  "invites": "integer"}
# The words of an answer meant for people, in English or in Korean.
LANG = query("lang", "string", "The words meant for people in the answer: English, or Korean with ko.",
             enum=("en", "ko"))
# The parts of a path that name the same thing in many calls.
LOGIN_ID = path("login_id", "string", "An account's ID, in any letter case.")
BACKUP = path("name", "string", "A backup's file name, as GET /api/v1/backups lists it.")
SONG = path("number", "integer", "A song's number; a CLUB set's is 100000 and its own.")
# The plays log's filter, read by the log's page of plays and by its file.
# The requests log's filter, read by the log's list and by its file.
REQUESTS_FILTER = (query("q", "string", "Only requests whose path, address or account ID has this word."),
                   query("kind", "string", "Only answers of this kind (ok, moved, refused or failed: 2xx, 3xx, 4xx or "
                                           "5xx), or of this very status."))
# Whether a long job's call waits for its end (the default) or answers 202 with the job at once (?wait=0).
WAIT = query("wait", "integer", "0: answer 202 with the job at once, to follow at GET /api/v1/jobs/{id}.",
             enum=(0, 1))
# What the admin's page of one player shows of them, as GET /api/v1/players/{login_id} and each change to them answer.
PLAYER_FIELDS = {"login_id": "string", "dj_name": "string", "player": "integer", "is_admin": "boolean",
                 "disabled": "boolean", "banned": "boolean", "ban_reason": "string|null", "created_at": "integer",
                 "last_login": "integer|null", "card_end": "string", "dj_card": "object", "exp_plays": "integer",
                 "exp_extra": "integer", "max_points": "integer", "unlimited_points": "boolean",
                 "points_shown": "integer", "levels": "integer", "picture": "integer", "summary": "object",
                 "recent": "array", "history": "array", "card_since": "integer|null", "old_cards": "array",
                 "crew": "object|null", "home_provider": "string|null", "admin_from": "string|null",
                 "blocked_by": "string|null", "held": "boolean"}
# One crew, as GET /api/v1/crews/{crew} and each change to it answer: its leader and an admin also get the invites it
# sent, an admin its members' IDs, its change log lines and its newest point rows.
CREW_FIELDS = {"crew": "integer", "name": "string", "emblem": "object", "created_at": "integer",
               "members_most": "integer", "members_count": "integer", "full": "boolean", "leader": "object|null",
               "points": "object", "places": "object", "members": "array", "race": "object", "week_start": "integer",
               "you": "object|null", "invites?": "array", "history?": "array", "ledger?": "array"}
CREW = path("crew", "integer", "A crew's number.")
# A crew's change: refused by its rules (400 refused, with the reason), for a crew, invite, member or player that is
# not there, and for a player who does not lead the crew.
CREW_ERRORS = ((400, "bad_request"), (400, "refused"), (403, "not_leader"), (404, "unknown_crew"))
# A set of CREW CHALLENGE's missions as an admin sees it, its missions within it.
SET_FIELDS = {"key": "string", "kind": "string", "source": "string", "title": "string", "words": "string",
              "level": "integer", "picture": "integer|null", "starts": "integer|null", "ends": "integer|null",
              "shown": "boolean", "playing": "boolean", "made_by": "string|null", "made_at": "integer|null",
              "missions": "array"}
SET_KEY = path("key", "string", "A set's key.")
MISSION = path("mission", "integer", "A mission's id in its set.")
SET_PARAMS = (body("words", "string", "Its words in the game: two lines of at most 50 letters or 29 of Hangul, broken at a space."),
              body("level", "integer", "The level a player needs for it, from 1."),
              body("picture", "integer", "Its picture in the game: a number of GET /api/v1/mission_pictures."),
              body("starts", "integer", "A special set's first moment (seconds since 1970)."),
              body("ends", "integer", "The moment a special set is over."))
MISSION_PARAMS = (
    body("title", "string", "Its title in the game: one line of at most 24 letters or 14 of Hangul.", required=True),
    body("stages", "array", "Its three stages: each a song, its pattern in POP and the effects on it.", required=True),
    body("needs", "object", "What it needs: score, combo, max_least, cool_most, good_most, miss_most, break_most, "
                            "all_combo, perfect; one at least.", required=True),
    body("first", "object", "What the first clear earns: max_points (0 to 2500) and crew_points (0 to 100)."),
    body("again", "object", "What each clear after it earns, in the same two."),
    body("people", "integer", "A crew mission's: how many of the crew clear it, 1 to 30."))
# An account's ways in, as its owner and (with more) an admin see them.
WAYS_FIELDS = {"password": "boolean", "home_provider": "string|null", "identities": "array", "providers": "array"}
ADMIN_WAYS_FIELDS = dict(WAYS_FIELDS, admin_from="string|null", blocked_by="string|null", held="boolean")
LOG_FILTER = (query("player", "integer", "Only this account's plays (its number)."),
              query("days", "integer", "Only the last 1, 7 or 30 days.", enum=(1, 7, 30)),
              query("q", "string", "Only songs whose title has this word, or the song of this number."))

# The Sign-in tab, one provider as it shows it, and an invitation.
SIGN_IN_FIELDS = {"fixed_by": "string|null", "providers": "array"}
PROVIDER_FIELDS = {"key": "string", "kind": "string|null", "name": "string", "enabled": "boolean", "state": "string",
                   "problem": "string|null", "missing": "array", "fields": "array", "people": "integer",
                   "last_sign_in": "integer|null", "waiting": "integer", "last_check": "object|null",
                   "tls": "object", "addresses?": "object"}
INVITATION_FIELDS = {"id": "string", "provider": "string|null", "player": "integer|null", "note": "string|null",
                     "made_by": "string", "made_at": "integer", "expires_at": "integer", "used_at": "integer|null"}

CALLS = [
    # ------------------------------------------------------------------------- the server, signing in and out
    Call("GET", "/api/v1/status", "anyone", SERVER,
         "That this is openDMT3, its version, the game's port, whether it hands out the launcher's updates, and the "
         "ways a launcher may sign in.",
         answer={"server": "string", "version": "string", "game_port": "integer", "updates": "boolean",
                 "sign_in": "object"}),
    Call("GET", "/api/v1/openapi.json", "anyone", SERVER,
         "This document: every call of the API, made from the table the guide and the routes are checked against.",
         answer={"openapi": "string", "info": "object", "paths": "object", "components": "object",
                 "security": "array"}),
    Call("POST", "/api/v1/session", "anyone", SERVER,
         "Sign in with an ID (or a directory's name for a person) and a password, or with a code of the launcher's "
         "browser or code way: the account and a token.",
         params=(body("login_id", "string", "The account's ID, or a name the server's directories sign in."),
                 body("password", "string", "Its password."),
                 body("code", "string", "The browser way's code, which the site's page sent to the loopback address."),
                 body("code_verifier", "string", "The browser way's PKCE verifier."),
                 body("redirect_uri", "string", "The browser way's loopback address, as it was sent."),
                 body("device_code", "string", "The code way's device code (POST /api/v1/session/code).")),
         answer=dict(ACCOUNT_FIELDS, token="string"), body_needed=True,
         errors=((400, "bad_request"), (400, "authorization_pending"), (400, "slow_down"), (400, "denied"),
                 (400, "expired"), (401, "wrong_sign_in"), (401, "wrong_code"), (403, "banned"), (403, "held"),
                 (403, "outside"), (429, "too_many_tries"), (503, "provider_unreachable"))),
    Call("POST", "/api/v1/session/code", "anyone", SERVER,
         "A code for the launcher's code way: the device code to poll POST /api/v1/session with, the user code the "
         "person types at the site's /code, the addresses to show and draw as a QR code, how often to ask and for "
         "how long.",
         answer={"device_code": "string", "user_code": "string", "address": "string", "address_with_code": "string",
                 "interval": "integer", "expires_in": "integer"},
         errors=((429, "too_many_tries"),)),
    Call("POST", "/api/v1/session/code/approve", "signed in", SERVER,
         "Your answer to a launcher's code: signed in as your account, or denied.",
         params=(body("user_code", "string", "The code the launcher shows.", required=True),
                 body("allow", "boolean", "true (the default): sign it in; false: deny it.")),
         answer={"approved": "boolean", "launcher": "object"},
         errors=((400, "bad_request"), (404, "unknown_code"), (429, "too_many_tries"))),
    Call("DELETE", "/api/v1/session", "signed in", SERVER,
         "Sign out: the token sent ends (a named token is revoked), and no other.", answer={"signed_out": "boolean"}),
    Call("GET", "/api/v1/licenses", "anyone", SERVER,
         "openDMT3's own licence, the parts the server and the launcher it hands out are made with and their licences, "
         "and the fonts the site serves, each licence with the faces it covers and its text in full.",
         params=(LANG,), answer={"own": "object", "parts": "array", "licenses": "array"}),
    # ---------------------------------------------------------------------------------------- your account
    Call("GET", "/api/v1/me", "signed in", ACCOUNT, "The account the token signs in.", answer=ACCOUNT_FIELDS),
    Call("POST", "/api/v1/me/dj_name", "signed in", ACCOUNT, "A new DJ name for the account.",
         params=(body("dj_name", "string", "The new name, 1 to 8 characters.", required=True),),
         answer=ACCOUNT_FIELDS, errors=((400, "bad_request"), (400, "refused"))),
    Call("POST", "/api/v1/me/password", "signed in", ACCOUNT,
         "A new password and a new card; the account's other tokens end, and the answer has a new one.",
         params=(body("password", "string", "The current password.", required=True),
                 body("new_password", "string", "The new one: 6 to 16 letters and digits.", required=True)),
         answer=dict(ACCOUNT_FIELDS, token="string"),
         errors=((400, "bad_request"), (400, "refused"), (403, "wrong_password"), (429, "too_many_tries"))),
    Call("POST", "/api/v1/me/card", "signed in", ACCOUNT,
         "A new card (a card transfer): the old card stops logging in at once; the launcher takes the new one at its "
         "next PLAY.",
         params=(body("password", "string", "The current password.", required=True),),
         answer=ACCOUNT_FIELDS,
         errors=((400, "bad_request"), (403, "wrong_password"), (429, "too_many_tries"))),
    Call("POST", "/api/v1/me/dj_card", "signed in", ACCOUNT,
         "The DJ card's icon, plate, pattern and comment, and the note skin (any of them).",
         params=(body("icon", "integer", "An icon's number from GET /api/v1/dj_cards."),
                 body("plate", "integer", "A plate's number from GET /api/v1/dj_cards."),
                 body("pattern", "integer", "A pattern's number from GET /api/v1/dj_cards."),
                 body("comment", "string", "One line over the plate, up to 12 characters."),
                 body("skin", "integer", "A note skin's number from GET /api/v1/dj_cards.")),
         answer=ACCOUNT_FIELDS, errors=((400, "bad_request"), (400, "refused"))),
    Call("GET", "/api/v1/dj_cards", "signed in", ACCOUNT,
         "The DJ card's choices this server has pictures for, the note skins with them, and the comment's length.",
         answer={"icon": "array", "plate": "array", "pattern": "array", "skin": "array", "comment_max": "integer"}),
    Call("GET", "/api/v1/dj_cards/{kind}/{number}.png", "signed in", ACCOUNT, "One choice's picture.",
         params=(path("kind", "string", "What the picture is.", enum=("icon", "plate", "pattern", "skin")),
                 path("number", "integer", "The choice's number.")),
         files="image/png", errors=((404, "not_found"),)),
    # ------------------------------------------------------------------------------------------- crews
    Call("GET", "/api/v1/crew_emblems", "signed in", CREWS,
         "A crew emblem's choices this server has pictures for: its plates and the patterns drawn over them.",
         answer={"plate": "array", "pattern": "array"}),
    Call("GET", "/api/v1/crew_emblems/{kind}/{number}.png", "signed in", CREWS, "One emblem choice's picture.",
         params=(path("kind", "string", "What the picture is.", enum=("plate", "pattern")),
                 path("number", "integer", "The choice's number.")),
         files="image/png", errors=((404, "not_found"),)),
    Call("GET", "/api/v1/crews", "signed in", CREWS,
         "Every crew by name: its emblem, leader, members, points in all and this week; an admin's token also gets "
         "each leader's ID.",
         answer={"crews": "array"}),
    Call("POST", "/api/v1/crews", "signed in", CREWS,
         "A new crew led by the caller (in no crew yet), with the basic emblem.",
         params=(body("name", "string", "Its name: 1 to 10 characters the game can show, unique in any letter case.",
                      required=True),),
         answer=CREW_FIELDS, status=201, errors=((400, "bad_request"), (400, "refused"))),
    Call("GET", "/api/v1/crews/{crew}", "signed in", CREWS,
         "One crew as its page shows it: its members by their points for it, its points and places, and the caller's "
         "part in it.",
         params=(CREW,), answer=CREW_FIELDS, errors=((404, "unknown_crew"),)),
    Call("DELETE", "/api/v1/crews/{crew}", "signed in", CREWS,
         "The crew disbanded, its members, invites and points with it (its leader's or an admin's).",
         params=(CREW,), answer={"disbanded": "integer", "name": "string"},
         errors=((403, "not_leader"), (404, "unknown_crew"))),
    Call("GET", "/api/v1/crews/{crew}/races", "signed in", CREWS,
         "A page of the crew's races in CREW RACE, newest first: whose, against whom, the two scores, won or lost.",
         params=(CREW, query("per", "integer", "Rows a page, 1 to 200 (without it, 8, as the crew's page shows them)."),
                 query("page", "integer", "The page, 1 the newest.")),
         answer={"crew": "integer", "won": "integer", "lost": "integer", "races": "array", "page": "integer",
                 "newer": "boolean", "older": "boolean", "last_page": "integer", "past": "boolean"},
         errors=((400, "bad_request"), (404, "unknown_crew"))),
    Call("POST", "/api/v1/crews/{crew}/join", "signed in", CREWS,
         "The caller joins the crew on its waiting invite; their other invites go.",
         params=(CREW,), answer=CREW_FIELDS, errors=((400, "refused"), (404, "unknown_crew"), (404, "unknown_invite"))),
    Call("POST", "/api/v1/crews/{crew}/invites", "signed in", CREWS,
         "The crew's leader invites a DJ in no crew; the invite waits seven days.",
         params=(CREW, body("player", "integer", "The DJ's account number.", required=True)),
         answer=CREW_FIELDS, status=201, errors=CREW_ERRORS + ((404, "unknown_player"),)),
    Call("DELETE", "/api/v1/crews/{crew}/invites/{player}", "signed in", CREWS,
         "A waiting invite taken back (the crew's leader's or an admin's).",
         params=(CREW, path("player", "integer", "The invited DJ's account number.")), answer=CREW_FIELDS,
         errors=((403, "not_leader"), (404, "unknown_crew"), (404, "unknown_invite"))),
    Call("POST", "/api/v1/crews/{crew}/leader", "signed in", CREWS,
         "A member becomes the crew's leader; the leader before stays a member (the leader's or an admin's).",
         params=(CREW, body("player", "integer", "The member's account number.", required=True)),
         answer=CREW_FIELDS, errors=CREW_ERRORS + ((404, "unknown_member"),)),
    Call("DELETE", "/api/v1/crews/{crew}/members/{player}", "signed in", CREWS,
         "A member taken out of the crew; their points stay with it (the leader's or an admin's, never the leader).",
         params=(CREW, path("player", "integer", "The member's account number.")), answer=CREW_FIELDS,
         errors=((400, "refused"), (403, "not_leader"), (404, "unknown_crew"), (404, "unknown_member"))),
    Call("POST", "/api/v1/crews/{crew}/name", "signed in", CREWS,
         "The crew's new name (its leader's or an admin's).",
         params=(CREW, body("name", "string", "1 to 10 characters the game can show, unique in any letter case.",
                            required=True)),
         answer=CREW_FIELDS, errors=CREW_ERRORS),
    Call("POST", "/api/v1/crews/{crew}/emblem", "signed in", CREWS,
         "The crew's emblem: a plate and the pattern drawn over it, either (its leader's or an admin's).",
         params=(CREW, body("plate", "integer", "A plate's number from GET /api/v1/crew_emblems."),
                 body("pattern", "integer", "A pattern's number from GET /api/v1/crew_emblems.")),
         answer=CREW_FIELDS, errors=CREW_ERRORS),
    Call("GET", "/api/v1/crews/{crew}/points", "admin", CREWS,
         "The crew's points in all and this week, and a page of its ledger, newest first: when, whose, how many, from "
         "where, why.",
         params=(CREW, query("per", "integer", "Rows a page, 1 to 200 (without it, 10, as the admin's crew page shows "
                                               "them)."),
                 query("page", "integer", "The page, 1 the newest.")),
         answer={"crew": "integer", "points": "object", "ledger": "array", "page": "integer", "newer": "boolean",
                 "older": "boolean", "last_page": "integer", "past": "boolean"},
         errors=((400, "bad_request"), (404, "unknown_crew"))),
    Call("POST", "/api/v1/crews/{crew}/points", "admin", CREWS,
         "An admin's change of the crew's points, with a reason: below 0 takes them, never past 0 in all.",
         params=(CREW, body("add", "integer", "The points to add, -1,000,000 to 1,000,000, not 0.", required=True),
                 body("reason", "string", "Why: 1 to 120 characters on one line.", required=True)),
         answer=CREW_FIELDS, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_crew"))),
    Call("POST", "/api/v1/crews/{crew}/members_most", "admin", CREWS,
         "How many members the crew holds: 1 to 100, never fewer than it has.",
         params=(CREW, body("most", "integer", "The members' most.", required=True)),
         answer=CREW_FIELDS, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_crew"))),
    Call("GET", "/api/v1/me/invites", "signed in", CREWS,
         "The caller's waiting invites, newest first: each crew, who asked and when.",
         answer={"invites": "array"}),
    Call("DELETE", "/api/v1/me/invites/{crew}", "signed in", CREWS,
         "The caller declines a crew's waiting invite; that crew cannot ask them again for seven days.",
         params=(CREW,), answer={"declined": "integer"}, errors=((404, "unknown_crew"), (404, "unknown_invite"))),
    Call("DELETE", "/api/v1/me/crew", "signed in", CREWS,
         "The caller leaves their crew; their points stay with it (a leader hands it over first).",
         answer={"left": "integer"}, errors=((400, "refused"),)),
    Call("GET", "/api/v1/djs", "signed in", CREWS,
         "The enabled DJs whose name has the words, at most 20, with their crew; for a leader's token, why their "
         "crew cannot invite each now (in_crew, invited, declined) or null.",
         params=(query("q", "string", "Words of the DJ name, in any letter case."),), answer={"djs": "array"}),
    Call("GET", "/api/v1/rankings/crews", "signed in", CREWS,
         "The crews by every point, or this week's (from its Monday at midnight on the server's clock), with places.",
         params=(query("by", "string", "What it ranks by.", enum=("total", "week")),),
         answer={"by": "string", "start": "integer|null", "rows": "array"}, errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/tokens", "signed in", ACCOUNT,
         "The account's named tokens, newest first, with when each was made and last used; never the tokens.",
         answer={"tokens": "array"}),
    Call("POST", "/api/v1/tokens", "signed in", ACCOUNT,
         "A new named token for the account: the token itself is in this answer only.",
         params=(body("name", "string", "What it is for: 1 to 40 characters on one line.", required=True),
                 body("scope", "string", "read: GET calls only, none of an admin's; write: every call the account "
                                         "may make.", required=True, enum=("read", "write"))),
         answer={"id": "string", "name": "string", "scope": "string", "created_at": "integer", "used_at": "null",
                 "token": "string"},
         status=201, errors=((400, "bad_request"), (400, "refused"))),
    Call("DELETE", "/api/v1/tokens/{id}", "signed in", ACCOUNT,
         "One of the account's named tokens revoked for good (it may be the one calling).",
         params=(path("id", "string", "The token's id: the 12 hex digits after odt3_."),),
         answer={"revoked": "string", "name": "string"}, errors=((404, "unknown_token"),)),
    Call("POST", "/api/v1/me/picture", "signed in", ACCOUNT,
         "A new picture for the site (PNG, JPEG, WebP or GIF, up to 2 MB), made a square of 256 pixels.",
         upload="application/octet-stream", answer=dict(ACCOUNT_FIELDS, picture="integer"),
         errors=((400, "refused"), (413, "too_large"))),
    Call("DELETE", "/api/v1/me/picture", "signed in", ACCOUNT, "The picture taken away.",
         answer=dict(ACCOUNT_FIELDS, picture="integer")),
    Call("DELETE", "/api/v1/me/sign_ins", "signed in", ACCOUNT,
         "Every sign-in on the site ends; the launcher's tokens and this one go on.", answer={"signed_out": "boolean"}),
    Call("GET", "/api/v1/me/identities", "signed in", ACCOUNT,
         "Your ways in: your own password (set or not), each sign-in provider linked to your account, your home "
         "provider, and the providers you may link.", answer=WAYS_FIELDS),
    Call("POST", "/api/v1/me/identities", "signed in", ACCOUNT,
         "Link a directory person to your account by signing in as them there; an OpenID Connect provider is linked "
         "in the browser, on the Account page (its address answered).",
         params=(body("provider", "string", "The provider's key.", required=True),
                 body("name", "string", "A directory's: the name it signs you in by."),
                 body("password", "string", "A directory's: your password there.")),
         answer=dict(WAYS_FIELDS, **{"address?": "string"}),
         errors=((400, "bad_request"), (400, "refused"), (401, "wrong_sign_in"), (404, "unknown_provider"),
                 (409, "linked"))),
    Call("DELETE", "/api/v1/me/identities/{id}", "signed in", ACCOUNT,
         "One way in taken off your account, never its last.",
         params=(path("id", "integer", "The way in's id (GET /api/v1/me/identities)."),), answer=WAYS_FIELDS,
         errors=((404, "unknown_identity"), (409, "last_way_in"))),
    Call("DELETE", "/api/v1/me", "signed in", ACCOUNT,
         "The account deleted, its plays and picture with it (never the only enabled admin's).",
         params=(body("password", "string", "Its password.", required=True),), answer={"deleted": "string"},
         errors=((400, "bad_request"), (400, "refused"), (403, "wrong_password"), (429, "too_many_tries"))),
    # ------------------------------------------------------------------------------------------ records
    Call("GET", "/api/v1/plays", "signed in", RECORDS,
         "The newest 50 plays, yours or everyone's, each marked when it beat its player's best; or the newest records.",
         params=(query("everyone", "boolean", "Everyone's plays (1), not only yours."),
                 query("records", "boolean", "The newest records (1): plays that beat their player's best.")),
         answer={"plays": "array", "total?": "integer"}),
    Call("GET", "/api/v1/rankings", "signed in", RECORDS,
         "One mode's ranking: by total, by the best 30's average, this week's, or this month's with the months "
         "before it.",
         params=(query("mode", "integer", "The mode, 0 to 255 (0 is STAR); without it, the first mode played."),
                 query("by", "string", "What it ranks by.", enum=("total", "best30", "week", "month"))),
         answer={"mode": "integer", "name": "string", "modes": "array", "by": "string", "rows": "array",
                 "start?": "integer", "past?": "array"},
         errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/rankings/levels", "signed in", RECORDS,
         "The ranking by level, then the experience in it: every enabled DJ with experience, highest first.",
         answer={"rows": "array"}),
    Call("GET", "/api/v1/rankings/songs", "signed in", RECORDS,
         "Each song's podium on one pattern of a mode (each DJ set's in CLUB): its first three DJs, the most played song "
         "first.",
         params=(query("mode", "integer", "The mode, 0 to 255 (0 is STAR); without it, the first mode played."),
                 query("pattern", "integer", "The pattern, 1 to 4; without it, 1. CLUB has none.",
                       enum=(1, 2, 3, 4)),
                 query("q", "string", "A word of the title or the composer, or a song's number.")),
         answer={"mode": "integer", "name": "string", "modes": "array", "pattern": "integer", "songs": "array",
                 "total": "integer"},
         errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/songs", "signed in", RECORDS,
         "Every song with what was played on it, or those whose title, composer or number Find matches; or CLUB's DJ "
         "sets.",
         params=(query("q", "string", "A word of the title or the composer, or a song's number."),
                 query("kind", "string", "The songs, or CLUB's DJ sets; without it, the songs.",
                       enum=("songs", "sets"))),
         answer={"songs": "array", "total": "integer"}, errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/songs/{number}", "signed in", RECORDS, "One song's boards, one per chart, or a CLUB set's board.",
         params=(SONG,),
         answer={"number": "integer", "title": "string", "genre": "string", "composer": "string", "charts": "array",
                 "jacket": "boolean", "set": "integer|null", "stages": "integer|null"},
         errors=((404, "unknown_song"),)),
    Call("GET", "/api/v1/songs/{number}/jacket.png", "signed in", RECORDS, "The song's picture.", params=(SONG,),
         files="image/png", errors=((404, "not_found"),)),
    Call("GET", "/api/v1/djs/{player}", "signed in", RECORDS,
         "A player's records: the DJ card, counts, best scores, recent plays, activity, places, the crew modes and crew.",
         params=(path("player", "integer", "The player's account number."),),
         answer={"player": "integer", "dj_name": "string", "dj_card": "object", "summary": "object", "bests": "array",
                 "recent": "array", "activity": "object", "places": "array", "modes": "object", "picture": "integer",
                 "crew": "object|null", "invite_to": "object|null"},
         errors=((404, "unknown_player"),)),
    Call("GET", "/api/v1/djs/{player}/picture.png", "signed in", RECORDS, "A player's picture on the site.",
         params=(path("player", "integer", "The player's account number."),), files="image/png",
         errors=((404, "not_found"),)),
    Call("GET", "/api/v1/cabinets", "signed in", RECORDS,
         "The cabinets connected now and who plays on each; with all, every cabinet seen (an admin's).",
         params=(query("all", "boolean", "Every cabinet seen (1), for an admin's token."),),
         answer={"cabinets": "array"}, errors=((403, "admin_only"), (403, "read_only"))),
    # ---------------------------------------------------------------------------------------- missions
    Call("GET", "/api/v1/missions", "signed in", MISSIONS,
         "CREW CHALLENGE as the caller finds it in the game now: the sets, each mission with what it needs and earns and "
         "the caller's best, their level, their crew and its bonus this week.",
         answer={"week": "object", "level": "integer", "crew": "object|null", "crew_bonus": "integer", "sets": "array"}),
    Call("GET", "/api/v1/mission_sets", "admin", MISSIONS,
         "Every mission set: the server's own and the admins', the hidden, the past and the coming too; how many players "
         "cleared a mission, and this week's clears.",
         answer={"sets": "array", "players": "integer", "clears_week": "integer"}),
    Call("POST", "/api/v1/mission_sets", "admin", MISSIONS,
         "A new set, hidden until it is shown.",
         params=(body("kind", "string", "What its missions are.", required=True, enum=("challenge", "special", "crew")),
                 body("title", "string", "Its title in the game: one line of at most 24 letters or 14 of Hangul.", required=True))
         + SET_PARAMS,
         answer=SET_FIELDS, status=201, errors=((400, "bad_request"), (400, "refused"))),
    Call("GET", "/api/v1/mission_sets/{key}", "admin", MISSIONS, "One set.", params=(SET_KEY,), answer=SET_FIELDS,
         errors=((404, "unknown_mission"),)),
    Call("POST", "/api/v1/mission_sets/{key}", "admin", MISSIONS,
         "An admin's set changed, the fields sent; its kind stays.",
         params=(SET_KEY, body("title", "string", "Its title in the game: one line of at most 24 letters or 14 of Hangul.")) + SET_PARAMS,
         answer=SET_FIELDS, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_mission"))),
    Call("DELETE", "/api/v1/mission_sets/{key}", "admin", MISSIONS,
         "An admin's set gone with its missions; the players' clears stay.",
         params=(SET_KEY,), answer={"removed": "string"}, errors=((400, "refused"), (404, "unknown_mission"))),
    Call("POST", "/api/v1/mission_sets/{key}/shown", "admin", MISSIONS,
         "Whether the set is in the game (the server's own sets too).",
         params=(SET_KEY, body("shown", "boolean", "true: in the game; false: hidden.", required=True)),
         answer=SET_FIELDS, errors=((400, "bad_request"), (404, "unknown_mission"))),
    Call("POST", "/api/v1/mission_sets/{key}/copy", "admin", MISSIONS,
         "A new set of an admin's with all that this one has, hidden until it is shown: how the server's own are changed.",
         params=(SET_KEY,), answer=SET_FIELDS, status=201, errors=((400, "refused"), (404, "unknown_mission"))),
    Call("POST", "/api/v1/mission_sets/{key}/missions", "admin", MISSIONS, "A mission added at the end of an admin's set.",
         params=(SET_KEY,) + MISSION_PARAMS, answer=SET_FIELDS, status=201,
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_mission"))),
    Call("POST", "/api/v1/mission_sets/{key}/missions/{mission}", "admin", MISSIONS,
         "A mission made anew as it is sent, in its place in the set.",
         params=(SET_KEY, MISSION) + MISSION_PARAMS, answer=SET_FIELDS,
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_mission"))),
    Call("DELETE", "/api/v1/mission_sets/{key}/missions/{mission}", "admin", MISSIONS,
         "A mission gone from an admin's set; the players' clears stay.",
         params=(SET_KEY, MISSION), answer=SET_FIELDS, errors=((400, "refused"), (404, "unknown_mission"))),
    Call("GET", "/api/v1/mission_pictures", "signed in", MISSIONS,
         "The numbers of the game's pictures a set may have, and whether this server has the pictures themselves.",
         answer={"numbers": "array", "pictures": "boolean"}),
    Call("GET", "/api/v1/mission_pictures/{number}.png", "signed in", MISSIONS, "One of those pictures.",
         params=(path("number", "integer", "The picture's number."),), files="image/png", errors=((404, "not_found"),)),
    Call("GET", "/api/v1/mission_songs", "admin", MISSIONS,
         "The songs a mission's stages are picked from, by title, each with POP's level on each pattern (0: no such "
         "chart).",
         answer={"songs": "array"}),
    # ---------------------------------------------------------------------------------------- downloads
    Call("GET", "/api/v1/download", "signed in", DOWNLOADS,
         "The installer's facts, the address the launcher asks for, the name the installer comes under, the game "
         "port, the players' site the page's QR code opens, and the project's releases.",
         answer={"installer": "object|null", "address": "string", "file": "string", "game_port": "integer",
                 "site": "string", "releases": "string"}),
    Call("GET", "/api/v1/download/windows", "signed in", DOWNLOADS,
         "The installer with this server's address on its end.", files="application/octet-stream",
         errors=((404, "no_installer"),)),
    # ------------------------------------------------------------------------------------ the admin's players
    Call("GET", "/api/v1/players", "admin", PLAYERS,
         "Every account, with whether it is disabled, its last login, its plays and last play, and its plays each day "
         "of the last 14, sorted as the Players tab sorts them.",
         params=(query("sort", "string", "The column to sort by (by ID when not given).",
                       enum=("id", "dj", "last", "played", "days", "plays")),
                 query("order", "string", "asc or desc (each column's own first order when not given).",
                       enum=("asc", "desc"))),
         answer={"players": "array", "sort": "string", "order": "string", "days_from": "integer"}),
    Call("GET", "/api/v1/players.csv", "admin", PLAYERS, "Every account as the Players tab's CSV file.",
         files="text/csv"),
    Call("POST", "/api/v1/players", "admin", PLAYERS,
         "An account made, with its password (made by the server when none is sent) and the message to send.",
         params=(body("login_id", "string", "The new account's ID.", required=True),
                 body("password", "string", "Its password; without one the server makes one."),
                 body("dj_name", "string", "Its DJ name; without one, the ID."),
                 body("is_admin", "boolean", "Whether it opens the admin pages too."), LANG),
         answer=dict(ACCOUNT_FIELDS, password="string", message="string"), status=201,
         errors=((400, "bad_request"), (400, "refused"))),
    Call("POST", "/api/v1/players/{login_id}/password", "admin", PLAYERS,
         "A new password (and card) the server makes, with the message to send.", params=(LOGIN_ID, LANG),
         answer={"login_id": "string", "password": "string", "message": "string"}, errors=((404, "unknown_player"),)),
    Call("POST", "/api/v1/players/{login_id}/dj_name", "admin", PLAYERS, "A player's DJ name.",
         params=(LOGIN_ID, body("dj_name", "string", "The new name, 1 to 8 characters.", required=True)),
         answer={"login_id": "string", "dj_name": "string"},
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_player"))),
    Call("POST", "/api/v1/players/{login_id}/admin", "admin", PLAYERS, "Admin rights given.", params=(LOGIN_ID,),
         answer={"login_id": "string", "is_admin": "boolean"}, errors=((404, "unknown_player"),)),
    Call("DELETE", "/api/v1/players/{login_id}/admin", "admin", PLAYERS,
         "Admin rights taken (never from the only enabled admin).", params=(LOGIN_ID,),
         answer={"login_id": "string", "is_admin": "boolean"}, errors=((400, "refused"), (404, "unknown_player"))),
    Call("POST", "/api/v1/players/{login_id}/disable", "admin", PLAYERS,
         "The account disabled (never the only enabled admin).", params=(LOGIN_ID,),
         answer={"login_id": "string", "disabled": "boolean"}, errors=((400, "refused"), (404, "unknown_player"))),
    Call("POST", "/api/v1/players/{login_id}/enable", "admin", PLAYERS, "The account enabled again.",
         params=(LOGIN_ID,), answer={"login_id": "string", "disabled": "boolean"}, errors=((404, "unknown_player"),)),
    Call("GET", "/api/v1/players/{login_id}/identities", "admin", PLAYERS,
         "A player's ways in: their own password (set or not), each provider linked with its subject there, their "
         "home provider, where their admin right comes from, the provider blocking them, whether they wait.",
         params=(path("login_id", "string", "The player's ID."),), answer=ADMIN_WAYS_FIELDS,
         errors=((404, "unknown_player"),)),
    Call("POST", "/api/v1/players/{login_id}/identities", "admin", PLAYERS,
         "A directory person linked to the player, by their stable ID there (from .../find).",
         params=(path("login_id", "string", "The player's ID."),
                 body("provider", "string", "The directory's key.", required=True),
                 body("subject", "string", "The person's stable ID there.", required=True)),
         answer=ADMIN_WAYS_FIELDS,
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_player"), (404, "unknown_provider"),
                 (409, "linked"), (503, "provider_unreachable"))),
    Call("DELETE", "/api/v1/players/{login_id}/identities/{id}", "admin", PLAYERS,
         "One way in taken off the player's account, never its last.",
         params=(path("login_id", "string", "The player's ID."), path("id", "integer", "The way in's id.")),
         answer=ADMIN_WAYS_FIELDS, errors=((404, "unknown_player"), (404, "unknown_identity"), (409, "last_way_in"))),
    Call("POST", "/api/v1/players/{login_id}/let_in", "admin", PLAYERS,
         "A player whose provider's first sign-in waits for an admin, let in.",
         params=(path("login_id", "string", "The player's ID."),), answer=PLAYER_FIELDS,
         errors=((404, "unknown_player"), (409, "not_held"))),
    Call("POST", "/api/v1/players/{login_id}/home_provider", "admin", PLAYERS,
         "The provider whose standing the player's account lives by (its blocks disable it), or none.",
         params=(path("login_id", "string", "The player's ID."),
                 body("provider", "string", "The provider's key; null: none.", required=True)),
         answer=PLAYER_FIELDS, errors=((400, "bad_request"), (404, "unknown_player"), (404, "unknown_provider"))),
    Call("POST", "/api/v1/players/{login_id}/admin_from", "admin", PLAYERS,
         "Where the player's admin right comes from: a provider's admin groups, or null (the admin pages').",
         params=(path("login_id", "string", "The player's ID."),
                 body("provider", "string", "The provider's key; null: the admin pages'.", required=True)),
         answer=PLAYER_FIELDS, errors=((400, "bad_request"), (404, "unknown_player"), (404, "unknown_provider"))),
    Call("DELETE", "/api/v1/players/{login_id}", "admin", PLAYERS, "The account deleted, its plays with it.",
         params=(LOGIN_ID,), answer={"deleted": "string"}, errors=((400, "refused"), (404, "unknown_player"))),
    Call("DELETE", "/api/v1/players/{login_id}/plays", "admin", PLAYERS,
         "The player's plays reset after a backup; the account, its DJ card and its settings stay.",
         params=(LOGIN_ID,), answer={"login_id": "string", "plays": "integer", "kept_as": "string"},
         errors=((404, "unknown_player"), (503, "interrupted"))),
    Call("DELETE", "/api/v1/plays", "admin", PLAYERS,
         "Every player's plays reset after a backup; accounts, DJ cards and settings stay.",
         answer={"plays": "integer", "kept_as": "string"}, errors=((503, "interrupted"),)),
    Call("GET", "/api/v1/players/{login_id}", "admin", PLAYERS,
         "One player as their admin page shows them: the account, the DJ card, the level, the MAX points, the ban, "
         "the crew, the newest plays and changes.", params=(LOGIN_ID,), answer=PLAYER_FIELDS,
         errors=((404, "unknown_player"),)),
    Call("POST", "/api/v1/players/{login_id}/max_points", "admin", PLAYERS,
         "The MAX points the game shows: a balance set, an amount added or taken, or unlimited on or off.",
         params=(LOGIN_ID, body("amount", "integer", "The balance, 0 to 999999."),
                 body("add", "integer", "Added to the balance (below 0: taken), -999999 to 999999."),
                 body("unlimited", "boolean", "Unlimited on (the game shows 999999) or off.")),
         answer=PLAYER_FIELDS, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_player"))),
    Call("POST", "/api/v1/players/max_points", "admin", PLAYERS,
         "MAX points added to (or taken from) many players at once, every player without login_ids.",
         params=(body("add", "integer", "Added to each balance (below 0: taken).", required=True),
                 body("login_ids", "array", "The players' IDs; without it, every player.")),
         answer={"players": "integer"}, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_player"))),
    Call("POST", "/api/v1/players/{login_id}/level", "admin", PLAYERS,
         "The level the game shows set; it grows from there as the player clears stages.",
         params=(LOGIN_ID, body("level", "integer", "1 to the game's last level.", required=True)),
         answer=PLAYER_FIELDS, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_player"))),
    Call("DELETE", "/api/v1/players/{login_id}/level", "admin", PLAYERS,
         "The level is the stages cleared's again.", params=(LOGIN_ID,), answer=PLAYER_FIELDS,
         errors=((404, "unknown_player"),)),
    Call("POST", "/api/v1/players/{login_id}/ban", "admin", PLAYERS,
         "The player banned: the game refuses their card, the site and the launcher their sign-in, with the reason.",
         params=(LOGIN_ID, body("reason", "string", "One line of 1 to 120 characters, shown to the player.",
                                required=True)),
         answer=PLAYER_FIELDS, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_player"))),
    Call("DELETE", "/api/v1/players/{login_id}/ban", "admin", PLAYERS, "The ban lifted.", params=(LOGIN_ID,),
         answer=PLAYER_FIELDS, errors=((404, "unknown_player"),)),
    Call("POST", "/api/v1/players/{login_id}/dj_card", "admin", PLAYERS,
         "The player's DJ card, by the rules of their own (POST /api/v1/me/dj_card).",
         params=(LOGIN_ID, body("icon", "integer", "An icon's number from GET /api/v1/dj_cards."),
                 body("plate", "integer", "A plate's number from GET /api/v1/dj_cards."),
                 body("pattern", "integer", "A pattern's number from GET /api/v1/dj_cards."),
                 body("comment", "string", "One line over the plate, up to 12 characters."),
                 body("skin", "integer", "A note skin's number from GET /api/v1/dj_cards.")),
         answer=PLAYER_FIELDS, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_player"))),
    Call("DELETE", "/api/v1/players/{login_id}/picture", "admin", PLAYERS, "The player's picture taken away.",
         params=(LOGIN_ID,), answer=PLAYER_FIELDS, errors=((404, "unknown_player"),)),
    Call("POST", "/api/v1/players/{login_id}/card", "admin", PLAYERS,
         "The player moved to a new card: the old card stops logging in at once; their launcher takes the new one at "
         "its next PLAY.", params=(LOGIN_ID,), answer=PLAYER_FIELDS, errors=((404, "unknown_player"),)),
    # ----------------------------------------------------------------- the admin's cabinets, status, notice, logs
    Call("POST", "/api/v1/cabinets/{id}/name", "admin", ADMIN, "The name the admin pages show for a cabinet.",
         params=(path("id", "integer", "The cabinet's number, as GET /api/v1/cabinets?all=1 gives it."),
                 body("name", "string", "Its name, up to 32 characters; empty, its address again.", required=True)),
         answer={"cabinets": "array"}, errors=((400, "bad_request"), (400, "refused"), (404, "unknown_cabinet"))),
    Call("GET", "/api/v1/launchers", "admin", ADMIN,
         "The launchers that asked this server's API since it started, the one heard last first: whose, from which "
         "PC, which version, when; now while heard within now_seconds.",
         answer={"launchers": "array", "anonymous": "object", "since": "integer", "now_seconds": "integer"},
         errors=((403, "admin_only"),)),
    Call("GET", "/api/v1/server", "admin", ADMIN,
         "The Status page: the version, the numbers, the last backup, maintenance, and what may want a look.",
         params=(LANG,),
         answer={"version": "string", "game_port": "integer", "started": "integer|null", "connected": "integer",
                 "accounts": "object", "cabinets": "integer", "today": "object", "week": "object", "month": "object",
                 "database_bytes": "integer", "last_backup": "integer|null", "maintenance": "boolean",
                 "look": "array", "song_list": "object", "hours": "object", "runner": "object",
                 "first_steps": "object"}),
    Call("GET", "/api/v1/server/cache", "admin", ADMIN,
         "The cache the services share, as the Server tab's Data tile shows it: whether one is set, its address (no "
         "password), whether it answers, its server and release, since when, why not, and the tile's words (away: the "
         "server reads from the database meanwhile) and notes (what waits for the next start, who set it, and last "
         "what a cache is worth with the server's layout); under Docker Compose, the command for a Valkey beside the "
         "server or the way back from it, with its words.",
         params=(LANG,),
         answer={"configured": "boolean", "address": "string|null", "up": "boolean|null", "server": "string|null",
                 "since": "number|null", "error": "string|null", "text": "string", "notes": "array",
                 "away": "boolean", "command": "string|null", "note": "string|null"}),
    Call("POST", "/api/v1/server/cache/test", "admin", ADMIN,
         "A cache tried as the Server tab's sheet checks it, nothing kept: it answers, signs in, is a release openDMT3 "
         "takes, writes, reads and deletes its keys, passes events on; each check's row, the first refusal's words "
         "with its next step (an ACL user without the rights: the command its admin runs).",
         params=(LANG, body("host", "string", "The cache's server.", required=True),
                 body("port", "integer", "Its port (6379)."), body("db", "integer", "Its database number (0)."),
                 body("user", "string", "An ACL user (none: the default user)."),
                 body("password", "string", "Its password (none: the one kept)."),
                 body("tls", "string", "off, on or verify.")),
         answer={"ok": "boolean", "name": "string|null", "version": "string|null", "checks": "array"},
         errors=((400, "bad_request"), (400, "refused"))),
    Call("GET", "/api/v1/server/services", "admin", ADMIN,
         "How the server's services run, as the Server tab's Network tile shows it: layout one (one process) or split "
         "(game, site and admin apart, each with its lamp), the command to the other layout where who runs the server "
         "takes one (./dmt3 layout under Docker Compose), and a note in the page's words.",
         params=(LANG,),
         answer={"layout": "string", "words": "string", "command": "string|null", "note": "string|null",
                 "services": "array"}),
    Call("GET", "/api/v1/server/settings", "admin", ADMIN,
         "The Server tab's settings: each by group with where its value comes from (a secret only as whether it is "
         "set), the database as it runs (its address without its password), and whether a change waits for the next "
         "start.",
         answer={"groups": "object", "restart": "boolean", "database": "object"}),
    Call("PATCH", "/api/v1/server/settings", "admin", ADMIN,
         "Settings kept in the data folder's files, for the next start or at once as each says; refused whole when "
         "one key is unknown, its value refused or the deployment gives it.",
         params=(body("changes", "object", "{key: value}, the keys GET gives; null takes a value away (its default "
                                           "again).", required=True),),
         answer={"groups": "object", "restart": "boolean", "database": "object", "waiting": "array"},
         errors=((400, "bad_request"), (400, "refused"), (409, "fixed"))),
    Call("POST", "/api/v1/server/settings/test", "admin", ADMIN,
         "A database server tried with the settings a change would keep and these over them: it signs in, answers, "
         "holds openDMT3's database and lets the user make a table; the server's words when it refuses, never the "
         "password.",
         params=(body("database", "object", "Any of kind, host, port, name, user, password, tls and tls_ca; a "
                                            "password not given is the one kept.", required=True),),
         answer={"ok": "boolean", "kind?": "string", "address?": "string", "ms?": "integer", "version?": "string",
                 "tls?": "boolean", "tables?": "boolean", "error?": "string", "reason?": "string",
                 "tls_problem?": "string", "host?": "string", "holds?": "object|null", "holds_reason?": "string",
                 "checks": "array"},
         errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/server/trust", "admin", ADMIN,
         "The trusted authorities every outgoing TLS connection trusts beside the system's (the ones added here, then "
         "the deployment's OPENDMT3_TRUST_CA), each with its subject, issuer, validity (state ok, soon in its last 30 "
         "days, expired, not_yet), SHA-256 fingerprint and source; and the connections' own authority files beside "
         "them.",
         answer={"authorities": "array", "own": "array"}),
    Call("POST", "/api/v1/server/trust", "admin", ADMIN,
         "Authorities trusted once checked: each a certificate authority (not a server's own), valid now; a bundle "
         "refused whole when one of it is not.",
         params=(body("pem", "string", "One certificate's PEM text, or several.", required=True),),
         answer={"added": "array"}, status=201,
         errors=((400, "bad_request"), (400, "not_pem"), (400, "not_ca"), (400, "expired"), (400, "not_yet_valid"),
                 (400, "too_large"), (400, "no_library"), (400, "bad_serial"), (409, "known"))),
    Call("DELETE", "/api/v1/server/trust/{fingerprint}", "admin", ADMIN,
         "An authority added here no longer trusted, by its SHA-256 fingerprint (its hex digits, 16 at least; colons "
         "may stay).",
         params=(path("fingerprint", "string", "The authority's fingerprint, as GET gives it."),),
         answer={"removed": "object"}, errors=((404, "unknown"), (409, "fixed"))),
    Call("GET", "/api/v1/server/settings/copy", "admin", ADMIN,
         "What Copy the data would copy: the database running now, the one the next start opens (each without its "
         "password) and what that one holds of openDMT3's now (its version and rows; null with the reason when it does "
         "not answer).",
         answer={"from": "object", "to": "object", "holds": "object|null", "reason?": "string"},
         errors=((409, "not_now"),)),
    Call("POST", "/api/v1/server/settings/copy", "admin", ADMIN,
         "The dry run of the copy the start that switches the database makes: a backup of the database (kept), every "
         "table's rows put into the database the next start opens and counted on both sides, then none of them kept "
         "(the target made at this version when empty). A job, followed to its end (?wait=0: its id at once).",
         params=(body("replace", "boolean", "Let the switch replace the data the target holds (false: the dry run and "
                                            "the switch refuse a target that holds any)."),
                 body("database", "object", "A database not kept yet to try it on, as the Test takes one (any of kind, "
                                            "host, port, name, user, password, tls and tls_ca over the settings a "
                                            "change would keep); without it, the one the next start opens."), WAIT),
         answer={"rows": "integer", "tables": "array", "backup": "string", "dry_run": "boolean"},
         errors=((400, "bad_request"), (400, "not_copied"), (409, "not_now"), (409, "holds_data"),
                 (502, "not_copied"))),
    # The admin's sign-in: the Sign-in tab's twins (api_signin.py).
    Call("GET", "/api/v1/server/sign_in", "admin", SIGN_IN,
         "The Sign-in tab: the sign-in providers in their order, each with its settings (a secret only as whether it "
         "is set) and where each comes from, its state, its people and the addresses it needs from this server.",
         answer=SIGN_IN_FIELDS),
    Call("PATCH", "/api/v1/server/sign_in", "admin", SIGN_IN,
         "The providers in a new order: the sign-in pages' keys and the order the form tries the directories in.",
         params=(body("order", "array", "Every provider's key, each once, in the new order.", required=True),),
         answer=SIGN_IN_FIELDS, errors=((400, "bad_request"), (400, "refused"), (409, "fixed"))),
    Call("POST", "/api/v1/server/sign_in/providers", "admin", SIGN_IN,
         "A new sign-in provider at the end of the list, with its kind and the fields given.",
         params=(body("key", "string", "Its key: a small letter, then small letters, digits and dashes (32 at most).",
                      required=True),
                 body("kind", "string", "oidc or ldap.", required=True, enum=("oidc", "ldap")),
                 body("fields", "object", "{field: value}: any of the kind's fields.")),
         answer=PROVIDER_FIELDS, status=201, errors=((400, "bad_request"), (400, "refused"), (409, "fixed"))),
    Call("GET", "/api/v1/server/sign_in/providers/{key}", "admin", SIGN_IN,
         "One sign-in provider, as the tab shows it.",
         params=(path("key", "string", "The provider's key."),), answer=PROVIDER_FIELDS,
         errors=((404, "unknown_provider"),)),
    Call("PATCH", "/api/v1/server/sign_in/providers/{key}", "admin", SIGN_IN,
         "A provider's fields kept; null takes one back to its default. Takes effect at once.",
         params=(path("key", "string", "The provider's key."),
                 body("fields", "object", "{field: value or null}.", required=True)),
         answer=PROVIDER_FIELDS,
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_provider"), (409, "fixed"))),
    Call("DELETE", "/api/v1/server/sign_in/providers/{key}", "admin", SIGN_IN,
         "A provider taken out of the list; the links of its people to their accounts stay.",
         params=(path("key", "string", "The provider's key."),), answer={"removed": "string"},
         errors=((404, "unknown_provider"), (409, "fixed"))),
    Call("POST", "/api/v1/server/sign_in/providers/{key}/test", "admin", SIGN_IN,
         "What the provider says of itself now: its discovery and keys, or the directory's address, TLS and service "
         "account; or why it cannot be used (a TLS failure with its code, db/tls.py's, and the name connected to).",
         params=(path("key", "string", "The provider's key."),),
         answer={"ok": "boolean", "ms?": "integer", "said?": "object", "error?": "string", "reason?": "string",
                 "tls_problem?": "string", "host?": "string"},
         errors=((404, "unknown_provider"),)),
    Call("POST", "/api/v1/server/sign_in/providers/{key}/test_person", "admin", SIGN_IN,
         "A directory person tried with their password, nothing made: what signing in would make of them.",
         params=(path("key", "string", "The provider's key."),
                 body("name", "string", "A name the directory signs in.", required=True),
                 body("password", "string", "Their password.", required=True)),
         answer={"ok": "boolean", "person?": "object", "error?": "string", "reason?": "string"},
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_provider"))),
    Call("POST", "/api/v1/server/sign_in/providers/{key}/find", "admin", SIGN_IN,
         "The directory's people a name finds, to link one to an account.",
         params=(path("key", "string", "The provider's key."),
                 body("name", "string", "A name the directory signs in.", required=True)),
         answer={"people": "array"},
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_provider"), (503, "provider_unreachable"))),
    Call("POST", "/api/v1/server/sign_in/providers/{key}/check", "admin", SIGN_IN,
         "The provider's standing check, now: who is still in good standing there, blocked, let back in.",
         params=(path("key", "string", "The provider's key."),),
         answer={"ok": "integer", "blocked": "integer", "ended": "integer", "lifted": "integer", "skipped": "integer",
                 "unreachable": "integer"},
         errors=((404, "unknown_provider"),)),
    Call("POST", "/api/v1/server/sign_in/providers/{key}/find_groups", "admin", SIGN_IN,
         "A directory's groups the name finds, to pick the groups that may sign in or have admin rights.",
         params=(path("key", "string", "The provider's key."),
                 body("name", "string", "A part of the group's name.", required=True)),
         answer={"groups": "array"},
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_provider"), (503, "provider_unreachable"))),
    Call("POST", "/api/v1/server/sign_in/test", "admin", SIGN_IN,
         "A provider not kept yet tried with the fields given (its client certificate and key among them, written "
         "for the try alone): what it says of itself, or why it cannot be used.",
         params=(body("kind", "string", "oidc or ldap.", required=True, enum=("oidc", "ldap")),
                 body("fields", "object", "{field: value}: any of the kind's fields.")),
         answer={"ok": "boolean", "ms?": "integer", "said?": "object", "error?": "string", "reason?": "string",
                 "tls_problem?": "string", "host?": "string"},
         errors=((400, "bad_request"), (400, "refused"))),
    Call("GET", "/api/v1/server/invitations", "admin", SIGN_IN,
         "Every invitation, the newest first: open, used and past.", answer={"invitations": "array"}),
    Call("POST", "/api/v1/server/invitations", "admin", SIGN_IN,
         "A one-use invitation to sign in through a provider: for a new account (a week), or to link an existing one "
         "(a day). Its link, which only this answer has, and the link's QR code.",
         params=(body("provider", "string", "The provider it works with; none: any that serves the players' "
                                                 "site."),
                 body("login_id", "string", "The account it links; none: a new account."),
                 body("note", "string", "Who it is for, up to 60 characters.")),
         answer=dict(INVITATION_FIELDS, link="string", svg="string"), status=201,
         errors=((400, "bad_request"), (400, "refused"), (404, "unknown_provider"), (404, "unknown_player"))),
    Call("POST", "/api/v1/server/invitations/{id}/link", "admin", SIGN_IN,
         "A new link for an open invitation, with its QR code; the old link stops working.",
         params=(path("id", "string", "The invitation's id."),), answer=dict(INVITATION_FIELDS, link="string",
                                                                              svg="string"),
         errors=((404, "unknown_invitation"),)),
    Call("DELETE", "/api/v1/server/invitations/{id}", "admin", SIGN_IN, "An open invitation taken back.",
         params=(path("id", "string", "The invitation's id."),), answer={"revoked": "string"},
         errors=((404, "unknown_invitation"),)),
    Call("GET", "/api/v1/server/invite", "admin", ADMIN,
         "The Players tab's invite: the site's address for players, whether another PC reaches it, and its QR code "
         "as an SVG picture.",
         params=(query("format", "string", "svg: the QR code itself (image/svg+xml) in place of the JSON.",
                       enum=("json", "svg")),),
         answer={"address": "string", "reached": "boolean", "svg": "string"}),
    Call("GET", "/api/v1/status/machine", "admin", ADMIN,
         "The Status page's Resources: the machine's processors, memory, disk and load now, the last day's points, "
         "and what takes the data folder's disk.",
         answer={"cores": "integer", "uptime": "integer|null", "cpu": "number|null", "memory": "object|null",
                 "disk": "object|null", "load": "array|null", "since": "integer", "every": "integer",
                 "points": "array", "disk_parts": "array"}),
    Call("POST", "/api/v1/server/stop", "admin", ADMIN,
         "Stop the server: the one that started it is asked to stop it.",
         answer={"asked": "string", "delete_data": "boolean", "stopping": "boolean", "runner": "object"}, status=202,
         errors=((409, "not_here"), (409, "asked_already"))),
    Call("POST", "/api/v1/server/restart", "admin", ADMIN,
         "Restart the server: the one that started it is asked to stop it and start it again.",
         answer={"asked": "string", "delete_data": "boolean", "stopping": "boolean", "runner": "object"}, status=202,
         errors=((409, "not_here"), (409, "asked_already"))),
    Call("POST", "/api/v1/server/remove", "admin", ADMIN,
         "Remove the server: the one that started it is asked to stop it and remove it, its data too when asked.",
         params=(body("delete_data", "boolean", "Whether the data folder goes too (a last copy of the database is "
                                                "kept beside it)."),),
         answer={"asked": "string", "delete_data": "boolean", "stopping": "boolean", "runner": "object"},
         status=202, body_needed=False, errors=((400, "bad_request"), (409, "not_here"), (409, "asked_already"))),
    Call("GET", "/api/v1/jobs", "admin", ADMIN, "The long jobs of the last hour (song list imports, restores), "
                                                "newest first.", params=(LANG,), answer={"jobs": "array"}),
    Call("GET", "/api/v1/jobs/{id}", "admin", ADMIN, "One job: the step it is on, how far it has come, how it ended.",
         params=(path("id", "string", "The job's id, as the call that started it gave it."), LANG),
         answer={"id": "string", "kind": "string", "who": "string", "state": "string", "started": "integer",
                 "ended": "integer|null", "step": "string|null", "steps": "array", "all_steps": "array",
                 "done": "integer|null", "total": "integer|null", "share": "number|null", "details": "object",
                 "result": "object|null", "error": "object|null", "title": "string", "step_text": "string",
                 "count_text": "string", "text": "string"},
         errors=((404, "unknown_job"),)),
    Call("GET", "/api/v1/server/song_list", "admin", ADMIN,
         "The Song list tab: the song list's state, the game's files found on the server PC with their lines, the "
         "places looked in, and whether the server shows its PC's other folders.",
         params=(LANG,), answer={"song_list": "object", "found": "array", "places": "array", "browse": "boolean"}),
    Call("POST", "/api/v1/server/song_list", "admin", ADMIN,
         "Import the song list (with its jackets and the DJ cards): from the client data the server was given (no "
         "body), from a path on the server PC (the client data in a folder or an archive, or a song list), or a song "
         "list as the body, up to 64 MB.",
         params=(body("path", "string", "The client data in a folder or an archive, or a song list, on the server "
                                        "PC."), WAIT),
         upload="application/zip", body_needed=False, answer={"song_list": "object", "lines": "array", "job": "string"},
         errors=((400, "bad_request"), (400, "refused"), (404, "no_game_folder"), (409, "busy"), (409, "not_read"),
                 (413, "too_large"))),
    Call("GET", "/api/v1/server/folders", "admin", ADMIN,
         "The Song list tab's folder browser: a folder of the server PC and the folders in it.",
         params=(query("path", "string", "The folder (the top, /, when not given)."),),
         answer={"path": "string", "up": "string|null", "folders": "array"}, errors=((400, "refused"),)),
    Call("GET", "/api/v1/server/first_steps", "admin", ADMIN,
         "A new server's first steps on the Status page (the song list read, a player, the installer to hand out, a "
         "launcher on this server), each done or left, and whether they show.",
         params=(LANG,), answer={"shown": "boolean", "hidden": "object|null", "steps": "array"}),
    Call("DELETE", "/api/v1/server/first_steps", "admin", ADMIN,
         "Hide the first steps for good, as the Status page's Hide does.",
         params=(LANG,), answer={"shown": "boolean", "hidden": "object", "steps": "array"}),
    Call("GET", "/api/v1/notice", "signed in", ADMIN, "The notice at the top of every page, or null.",
         answer={"notice": "object|null"}),
    Call("POST", "/api/v1/notice", "admin", ADMIN, "Set the notice (an empty text clears it).",
         params=(body("text", "string", "One line of up to 200 characters.", required=True),),
         answer={"notice": "object|null"}, errors=((400, "bad_request"), (400, "refused"))),
    Call("DELETE", "/api/v1/notice", "admin", ADMIN, "Clear the notice.", answer={"notice": "null"}),
    Call("GET", "/api/v1/maintenance", "signed in", ADMIN,
         "Whether the server is in maintenance (the game server refuses card logins), since when, and by whom.",
         answer={"on": "boolean", "at?": "integer", "by?": "string"}),
    Call("POST", "/api/v1/maintenance", "admin", ADMIN,
         "Maintenance on: the game server refuses every card login; cabinets online stay connected.",
         answer={"on": "boolean", "at": "integer", "by": "string"}),
    Call("DELETE", "/api/v1/maintenance", "admin", ADMIN, "Maintenance off: the cabinets log in again.",
         answer={"on": "boolean"}),
    Call("GET", "/api/v1/log", "admin", ADMIN, "The newest changes and game messages, and how many there are.",
         answer={"changes": "array", "messages": "array", "counts": "object"}),
    Call("GET", "/api/v1/log/plays", "admin", ADMIN,
         "Every play the filter leaves, 50 a page, newest first, with what it leaves counted.",
         params=LOG_FILTER + (query("page", "integer", "The page, from 1."),),
         answer={"plays": "array", "totals": "object", "older": "boolean", "newer": "boolean", "page": "integer",
                 "people": "array"},
         errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/log/plays.csv", "admin", ADMIN, "Every play the filter leaves, all its pages, as CSV.",
         params=LOG_FILTER, files="text/csv", errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/log/requests", "admin", ADMIN,
         "The requests log: the last day by half hours, and the newest requests the filter leaves (a page of them with "
         "per, as the Logs tab shows them).",
         params=REQUESTS_FILTER + (query("per", "integer", "Requests a page, 1 to 200 (without it, the newest 200)."),
                                   query("page", "integer", "The page, 1 the newest.")),
         answer={"chart": "array", "most": "integer", "day": "object", "requests": "array", "found": "integer",
                 "kept": "integer", "bytes": "integer", "page": "integer", "newer": "boolean", "older": "boolean",
                 "last_page": "integer", "past": "boolean"},
         errors=((400, "bad_request"),)),
    Call("GET", "/api/v1/log/requests.csv", "admin", ADMIN, "Every request the log keeps that the filter leaves, as "
                                                            "CSV.", params=REQUESTS_FILTER, files="text/csv",
         errors=((400, "bad_request"),)),
    # ------------------------------------------------------------------------------------ the admin's backups
    Call("GET", "/api/v1/backups", "admin", BACKUPS, "Every backup, newest first, and how many of each kind stay.",
         answer={"backups": "array", "keep": "integer"}),
    Call("POST", "/api/v1/backups", "admin", BACKUPS, "Back the database up now.", answer={"made": "string"},
         status=201),
    Call("POST", "/api/v1/backups/upload", "admin", BACKUPS,
         "A database file kept as a backup of the kind upload once it passes the checks, up to 256 MB.",
         upload="application/octet-stream", answer={"uploaded": "string"}, status=201,
         errors=((400, "refused"), (413, "too_large"))),
    Call("GET", "/api/v1/backups/{name}", "admin", BACKUPS, "A backup's file.", params=(BACKUP,),
         files="application/vnd.sqlite3", errors=((404, "unknown_backup"),)),
    Call("DELETE", "/api/v1/backups/{name}", "admin", BACKUPS, "A backup deleted.", params=(BACKUP,),
         answer={"deleted": "string"}, errors=((404, "unknown_backup"),)),
    Call("POST", "/api/v1/backups/{name}/restore", "admin", BACKUPS,
         "The database put back to a backup, the current one backed up first.", params=(BACKUP, WAIT),
         answer={"restored": "string", "kept_as": "string"},
         errors=((400, "refused"), (404, "unknown_backup"), (503, "interrupted"))),
]


# ------------------------------------------------------------------------------------------ the OpenAPI document

def _schema(type_name):
    """A field's JSON schema from the table's type: "integer", or "object|null" for a field that may be null."""
    types = type_name.split("|")
    return {"type": types[0] if len(types) == 1 else types}


def _answer_schema(fields):
    """An answer's main fields as an object's schema: those without ? are in every answer (required)."""
    properties = {name.rstrip("?"): _schema(kind) for name, kind in fields.items()}
    required = [name for name in fields if not name.endswith("?")]
    return {"type": "object", "properties": properties, "required": required}


# What any call may answer beside its own errors: another method than its own (405), its caller past its share of the
# server's work (429, with Retry-After), and the server failing (500); a call with a JSON body, that body past the
# site's limit (413). docs/api.md's Errors say them once for all.
SHARED = ((405, "method_not_allowed"), (429, "too_many_requests"), (500, "server_error"))
TOO_LARGE = (413, "too_large")


def _refusals(call):
    """Every error a call can answer, by status: its own, then what every call with a token answers (401 sign_in), an
    admin's to another account's token (403 admin_only), a read-only named token's (403 read_only), and what any
    call may answer (SHARED; TOO_LARGE for a JSON body)."""
    errors = list(call.errors)
    if call.who != "anyone":
        errors.append((401, "sign_in"))
    if call.who == "admin":
        errors.append((403, "admin_only"))
    if call.who != "anyone" and (call.who == "admin" or call.method not in ("GET", "HEAD")):
        errors.append((403, "read_only"))
    if call.where("body"):
        errors.append(TOO_LARGE)
    errors.extend(SHARED)
    by_status = {}
    for status, code in errors:
        if code not in by_status.setdefault(status, []):
            by_status[status].append(code)
    return by_status


def openapi(version):
    """The OpenAPI 3.1 document of the API, made from CALLS: each call's method and path, who may make it (x-who, and
    no security for anyone), its parameters, its body (JSON, or a file), its answer's main fields or its file, and its
    errors."""
    paths = {}
    for call in CALLS:
        operation = {"operationId": call.name, "summary": call.summary, "tags": [call.area], "x-who": call.who}
        parameters = [{"name": p.name, "in": p.where, "required": p.required, "description": p.doc,
                       "schema": dict(_schema(p.type), **({"enum": p.enum} if p.enum else {}))}
                      for p in call.params if p.where in ("path", "query")]
        if parameters:
            operation["parameters"] = parameters
        fields = call.where("body")
        content = {}
        if fields:
            # A JSON object with the call's fields; those the call needs are required.
            content["application/json"] = {"schema": {
                "type": "object", "required": [p.name for p in fields if p.required], "properties": {
                    p.name: dict(_schema(p.type), description=p.doc, **({"enum": p.enum} if p.enum else {}))
                    for p in fields}}}
        if call.upload:
            # The file itself is the body.
            content[call.upload] = {"schema": {"type": "string", "format": "binary"}}
        if content:
            needed = call.body_needed
            if needed is None:
                # A file to upload is the body; a JSON body is needed when one of its fields is.
                needed = bool(call.upload) and not fields or any(p.required for p in fields)
            operation["requestBody"] = {"required": needed, "content": content}
        if call.files:
            answer = {"description": call.summary, "content": {call.files: {
                "schema": {"type": "string", "format": "binary"}}}}
        else:
            answer = {"description": call.summary, "content": {"application/json": {
                "schema": _answer_schema(call.answer)}}}
        operation["responses"] = {str(call.status): answer}
        if any(p.name == "wait" for p in call.params):
            # ?wait=0: the job just started, its id alone, to follow at GET /api/v1/jobs/{id}.
            operation["responses"]["202"] = {"description": "The job started (?wait=0): its id, to follow at GET "
                                                            "/api/v1/jobs/{id}.",
                                             "content": {"application/json": {"schema": _answer_schema(
                                                 {"job": "string"})}}}
        for status, codes in sorted(_refusals(call).items()):
            operation["responses"][str(status)] = {"description": ", ".join(codes), "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Error"}}}}
        if call.who == "anyone":
            # No token needed.
            operation["security"] = []
        paths.setdefault(call.path, {})[call.method.lower()] = operation
    return {
        "openapi": "3.1.0",
        "info": {"title": "openDMT3 API", "version": version,
                 "description": "Everything the site shows and does, as JSON. Sign in with POST /api/v1/session, or "
                                "make a named token on My account, and send the token as Authorization: Bearer. "
                                "x-who says who may make each call: anyone, signed in (any account's token) or admin "
                                "(an admin account's). docs/api.md in the repository says the rest."},
        "paths": paths,
        "components": {
            "securitySchemes": {"token": {"type": "http", "scheme": "bearer",
                                          "description": "A sign-in token from POST /api/v1/session, or a named token "
                                                         "(odt3_...) made on My account."}},
            "schemas": {"Error": {"type": "object", "required": ["error"], "properties": {"error": {
                "type": "object", "required": ["code", "message"],
                "properties": {"code": {"type": "string"}, "message": {"type": "string"}}}}}},
        },
        "security": [{"token": []}],
    }
