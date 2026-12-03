# The API

Everything the site shows and does can be read and done through this API too: the launcher uses it to sign players in
and out, and a program of your own can make accounts, back the database up or post the newest records. It lives on
the site's port under `/api/v1/`, takes JSON bodies and answers JSON, or a file where a call hands one out. The admin
site's port (4731, [admin.md](admin.md#the-admin-site)) answers the same calls with the same tokens: a script on the
server PC may use either; an address the API gives (the invite, the installer's) is the players' site's on both.
What each admin page shows and does, beside its calls here: [admin.md](admin.md).

## A first call

A few calls answer anyone, as the server's status does; the rest take a token. A named token, made on the site under
**My account**, **API tokens** ([Named tokens](#named-tokens)), is the shortest way for a program:

```sh
curl -s http://SERVER:4730/api/v1/status
curl -s -H "Authorization: Bearer odt3_..." http://SERVER:4730/api/v1/rankings
```

The first answers `{"server": "openDMT3", "version", "game_port", "updates"}`; the second, the ranking of the first
mode played, by each DJ's total ([Calls](#calls) has every one).

## Signing in and out

`POST /api/v1/session` with `{"login_id": "NOVA", "password": "..."}` answers the account and a token:

```json
{"login_id": "NOVA", "dj_name": "DJ NOVA", "card": "...", "is_admin": false, "player": 2, "dj_card": {...}, "token": "..."}
```

Send the token with every other call as `Authorization: Bearer <token>`. It lasts 30 days, and stops working sooner
when the account's password changes or the account is banned (for good: lifting the ban does not bring it back),
while the account is disabled, or when the token is signed out:
`DELETE /api/v1/session`, sent with a token, ends that token and no other (the launcher's **Sign out** does so, and a
launcher signed in on another PC stays signed in). Signing out on the site (the players' or the admin site) ends the
account's sign-ins on both sites, not the tokens; the tokens are never cookies, so each site's own sign-in has nothing
to do with them.

Sign-ins answer `429` (`too_many_tries`) for a few minutes after too many wrong passwords: 5 for one ID from one
address (the addresses of one IPv6 /64 count as one; the address's other IDs go on), 30 from one address for any
IDs, or 10 for one ID from anywhere, each within 10 minutes; and past 20 sign-ins a minute from one address, right or
wrong. Its `Retry-After` says how many seconds to wait. A sign-in from the server PC itself never waits for an ID's
wrong passwords from elsewhere, and a banned account's right password is never counted as a wrong one. Each port
counts its own: the players' site's (its sign-in page, and the API on its port) apart from the admin site's (its
sign-in page, and the API on the admin port), which holds back none of the visits only the server PC makes.

**The launcher's browser and code ways.** A launcher signs in without typing a password into it in two more ways,
each answered as a password's sign-in is. *The browser way* (RFC 8252): the launcher listens on its own PC's loopback
address (`http://127.0.0.1:<port>/...` or `http://[::1]:<port>/...`), makes a PKCE verifier and its S256 challenge,
and opens `/signin/launcher?redirect_uri=...&code_challenge=...&code_challenge_method=S256&state=...` in the browser;
the person signs in on the site any way it has, says yes to signing the launcher in as that account, and the browser
goes back to the loopback address with `code` and `state`; the launcher checks the state and sends `POST
/api/v1/session {"code", "code_verifier", "redirect_uri"}` within a minute. *The code way* (RFC 8628's shape):
`POST /api/v1/session/code` gives a `device_code` and a `user_code` (`BCDF-GHJK`) and the address to open (`address`,
or `address_with_code`, which carries the code, for a QR code); the person opens it on any device, signs in, sees the
launcher's address and version, and approves or denies it (or sends `POST /api/v1/session/code/approve`); meanwhile the
launcher sends `POST /api/v1/session {"device_code"}` every `interval` seconds: `400 authorization_pending` until the
person answers, `400 slow_down` when it asks sooner (wait 5 seconds more), `400 denied`, `400 expired` after
`expires_in` seconds or once used, then the account and its token, once.

**Sign-in providers.** A server may also sign people in through OpenID Connect providers (Keycloak, Authentik, Entra
ID, ...) and LDAP directories (Active Directory, OpenLDAP, ...), its admins' Sign-in tab and its calls below. A
directory that serves the launcher's door takes `POST /api/v1/session` too: the `login_id` is then the openDMT3 ID of
an account linked to the directory, or the person's name there (up to 256 characters: `alice`, `alice@corp.example`,
`CORP\alice`), with the directory's password. Each try checks one password against its own owner: an account's own
password first, then each directory link the account or the name has, then each directory that makes accounts for new
people. A directory is asked at most 3 times in 30 minutes for one person's wrong passwords, so guesses sent to this
server never lock anyone out of the directory; past those, a wrong password answers `401` without asking it. Every
way counts toward the limits above as one try.

```sh
TOKEN=$(curl -s -X POST http://SERVER:4730/api/v1/session -H 'Content-Type: application/json' \
  -d '{"login_id": "NOVA", "password": "pass1234"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -s -H "Authorization: Bearer $TOKEN" http://SERVER:4730/api/v1/rankings
curl -s -X DELETE -H "Authorization: Bearer $TOKEN" http://SERVER:4730/api/v1/session
```

## The OpenAPI document

`GET /api/v1/openapi.json` answers without a token: it holds no data. It is OpenAPI 3.1, for tools that read it (Swagger
UI, code generators): each call's method and path, who may make it (`x-who`: `anyone`, `signed in` or `admin`), its
parameters, its body, the main fields of its answer or the file it gives, and its errors. It is made from the table of
calls in `opendmt3/server/web/calls.py`, and `tests/server/test_api.py` checks that table against the routes the server
serves, against this guide (each call's who, what it takes and its errors) and against each call's real answer. This
guide stays the one written for people.

## Named tokens

A program of your own can sign in with a named token instead of a password: make one on **My account**, **API tokens**
(or with `POST /api/v1/tokens`), with a name that says what it is for and a scope. `read` makes `GET` calls only, and
none of an admin's; `write` makes every call its account may. The token (it starts with `odt3_`) shows once; the
server keeps only a hash of it, so a lost one cannot be shown again: make another. Send it as any token,
`Authorization: Bearer <token>`.

A named token does not expire. It acts as its account, with the account's rights at each call: it stops while the
account is disabled and goes with the account. Revoking it (on the page, with `DELETE /api/v1/tokens/{id}`, or with
`DELETE /api/v1/session` sent with it, a read-only token too) ends it for good, and so do a new password for the
account and a ban. What a call
changes goes into the change log under the ID with the token's name: `NOVA (token nightly backup)`. A read-only token
gets `403 read_only` for anything but a `GET` and for an admin's call, and no admin's part of an answer (the cabinets'
addresses, who set the notice). A restore puts the tokens back as the backup has them, as it does the passwords.

```sh
curl -s -H "Authorization: Bearer odt3_..." 'http://SERVER:4730/api/v1/plays?records=1'
```

## Calls

**Who** may call: `anyone`, without a token; `signed in`, with the token of any account; `admin`, with an admin
account's token. **Takes** is what a call reads: the fields of its JSON body (`{"name"}`) or of its query (`?mode=`);
a `{name}` in a path is part of the address. Each field of a body is of its JSON kind: text a string, a switch `true`
or `false`, a number a whole number; another kind (`"false"`, `null` for text, `"5"` for a number) answers
`400 bad_request` with the field named, and nothing changes. A JSON body is at most 64 KB (`413 too_large`).
**Errors** are the call's own. Besides them, a call that needs a token
answers `401 sign_in` without one that works, an admin's call answers `403 admin_only` to another account's token,
and a read-only named token gets `403 read_only` for anything but a `GET` and for an admin's call
([Errors](#errors)). Words meant for people in an answer (a message to send, a line to look at, a font's faces) are in
English, or in Korean with `?lang=ko`. What a call changes goes into the change log (the admin pages' **Logs**) under the
caller's ID, as the same change on the site does.

### The server, signing in and out

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /health` | anyone | | `{"ok": true, "version", "run"}` (`run` a mark of this run of the server, new at each start), or `503` with `{"ok": false, "version", "reason"}` while the database cannot be opened or written (what the Docker image's health check reads); never kept on the way (`Cache-Control: no-store`) | | (none) |
| `GET /api/v1/status` | anyone | | `{"server": "openDMT3", "version", "game_port", "updates", "sign_in"}`; `updates` is whether `/updates/` hands out the launcher's update packages; `sign_in`, the ways a launcher may sign in: `{"password": true, "directory_names", "browser", "code", "providers": [{"key", "name", "kind"}]}`, `directory_names` whether the password form takes a directory's names (a directory serves the launcher), `providers` the sign-in providers that serve the launcher, in their order (below) | | (the launcher's server check) |
| `GET /api/v1/openapi.json` | anyone | | the OpenAPI 3.1 document of every call under `/api/v1/` (below) | | (programs that read OpenAPI) |
| `GET /updates/{name}` | anyone | | one file of the launcher's update feed in `data/updates/`: `releases.win.json`, a `.nupkg` or its `.sig` | `404` (as text) for any other name | (the launcher's updates) |
| `POST /api/v1/session` | anyone | `{"login_id", "password"}`: an ID, or a name one of the server's directories signs in (below); or the launcher's browser way, `{"code", "code_verifier", "redirect_uri"}`; or its code way, `{"device_code"}` (below) | the account and a token (above) | `400 bad_request`, `400 authorization_pending`, `400 slow_down`, `400 denied`, `400 expired` (the code way, below), `401 wrong_sign_in`, `401 wrong_code` (a browser way's code used, past its minute, or not this verifier's and address's), `403 banned` (the right password of a banned account: the error has the ban's `reason` beside its `message`, which says it too: `this account is banned: <reason>`), `403 held` (the right directory password of a person whose account waits for an admin to let them in), `403 outside` (the right directory password of a person in none of the groups the server takes), `429 too_many_tries`, `503 provider_unreachable` (no directory that could sign the person in answered; `Retry-After`) | Sign in |
| `POST /api/v1/session/code` | anyone | | the code way's code: `{"device_code", "user_code", "address", "address_with_code", "interval": 5, "expires_in": 600}` (below) | `429 too_many_tries` (10 codes from one address in 10 minutes) | (the launcher's Sign in with a code) |
| `POST /api/v1/session/code/approve` | signed in | `{"user_code", "allow"}`, `allow` true (the default) or false | `{"approved", "launcher": {"address", "version", "made_at"}}`: the launcher that asked, signed in as your account or denied | `400 bad_request`, `404 unknown_code` (none waiting with it), `429 too_many_tries` (5 wrong codes from one address in 10 minutes) | A launcher's code |
| `DELETE /api/v1/session` | signed in | | `{"signed_out": true}`: the token sent no longer works (a named token is revoked, a read-only one too); the account's other tokens and its sign-ins on the site go on | | Sign out |
| `GET /api/v1/licenses` | anyone | `?lang=` | `{"own": {"name", "text"}, "parts": [{"part", "used_for", "license"}], "licenses": [{"name", "faces", "text"}]}`: openDMT3's own license (its text `null` when the server has no `LICENSE` beside the package), the parts the server and the launcher it hands out are made with, each with what it is used for and its license, and the fonts the site serves, each license with the faces it covers and its text in full | | Licenses |

### Your account

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/me` | signed in | | the account: `login_id`, `dj_name`, `card` (the number the game logs in with), `card_since` (when it was dealt; null: when the account was made), `is_admin`, `player` (its number), `dj_card` (below), `crew` (the crew it is in: `{"crew", "name", "emblem", "role"}`, null outside one) and `invites` (how many crews' invites wait for it) | | Home, your DJ |
| `POST /api/v1/me/dj_name` | signed in | `{"dj_name"}` | the account, renamed | `400 bad_request`, `400 refused` (1 to 8 characters) | My account, DJ name |
| `POST /api/v1/me/password` | signed in | `{"password": <current>, "new_password"}` | the account and a new token: a new password gives a new card, and the old tokens end | `400 bad_request`, `400 refused` (6 to 16 letters and digits), `403 wrong_password`, `429 too_many_tries` | My account, password |
| `POST /api/v1/me/card` | signed in | `{"password"}` | the account with its new card: the account moves to a new card number (the Platinum Crew service's card transfer); the old one stops logging in at once and is never dealt again, the account's tokens go on, and the launcher takes the new card at its next PLAY | `400 bad_request`, `403 wrong_password`, `429 too_many_tries` | My account, Security, member card |
| `POST /api/v1/me/dj_card` | signed in | any of `{"icon", "plate", "pattern", "comment", "skin"}` | the account with its card: numbers from `GET /api/v1/dj_cards`, a comment of up to 12 characters | `400 bad_request`, `400 refused` (a number without a picture, a longer comment) | My account, DJ card |
| `GET /api/v1/dj_cards` | signed in | | the choices this server has pictures for: `{"icon": [{"number", "grade"}], "plate": [...], "pattern": [...], "skin": [...], "comment_max": 12}` (`skin`: the note skins, the notes a song is drawn with); empty lists before it read them from its owner's game files | | My account, DJ card |
| `GET /api/v1/dj_cards/{kind}/{number}.png` | signed in | `kind`: `icon`, `plate`, `pattern` or `skin` | one choice's picture (PNG) | `404 not_found` | My account, DJ card |
| `GET /api/v1/tokens` | signed in | | `{"tokens": [{"id", "name", "scope", "created_at", "used_at"}]}`: your named tokens, newest first, with when each was made and last used (null: never); never the tokens themselves | | My account, API tokens |
| `POST /api/v1/tokens` | signed in | `{"name", "scope"}`, `scope` `read` or `write` | `201` with the token's `id`, `name`, `scope`, `created_at`, `used_at` and `token`, the token itself, which this answer alone has | `400 bad_request`, `400 refused` (a name of 1 to 40 characters on one line, a scope of `read` or `write`, 20 tokens at most) | My account, make a token |
| `DELETE /api/v1/tokens/{id}` | signed in | | `{"revoked": id, "name"}`: the token ends for good (it may be the one calling: a read-only token may end itself, not another) | `404 unknown_token` | My account, revoke a token |
| `POST /api/v1/me/picture` | signed in | the picture itself as the body: PNG, JPEG, WebP or GIF, up to 2 MB and 4096 × 4096 pixels | the account with `picture`, how many pictures it has had (its address `/pictures/{player}.png?v={picture}` changes with each); the server keeps a square of 256 pixels cut from the middle, made again from its pixels alone. The site's own: the game shows the DJ icon | `400 refused` (not a picture), `413 too_large` | My account, Profile, picture |
| `DELETE /api/v1/me/picture` | signed in | | the account with `picture` 0 | | My account, Profile, remove the picture |
| `DELETE /api/v1/me/sign_ins` | signed in | | `{"signed_out": true}`: every sign-in on the site ends; the launcher's tokens and the token calling go on | | My account, Security, sign out everywhere else |
| `GET /api/v1/me/identities` | signed in | | your ways in: `{"password", "home_provider", "identities", "providers"}`, `password` whether your account has a password of its own, `home_provider` the provider whose standing your account lives by (null: none), `identities` each provider linked to it (`{"id", "provider", "provider_name", "kind", "name", "linked_at", "linked_by", "last_sign_in", "standing", "standing_note"}`, `standing` one of `ok`, `ended` and `unreachable`), `providers` those you may link (`{"key", "name", "kind"}`) | | My account, ways in |
| `POST /api/v1/me/identities` | signed in | `{"provider", "name", "password"}`: a directory, with your name and password there | your ways in, the directory's person linked; for an OpenID Connect provider (`{"provider"}` alone), your ways in and `address`, the Account page where its Link signs you in there in the browser (the link ties that provider's person to the account signed in on that browser) | `400 bad_request`, `400 refused` (a provider that cannot be used now), `401 wrong_sign_in` (the directory does not sign that name and password in: counted toward its guesses), `404 unknown_provider`, `409 linked` (that person is linked to an account already) | My account, ways in, link |
| `DELETE /api/v1/me/identities/{id}` | signed in | | your ways in, that one gone | `404 unknown_identity`, `409 last_way_in` (your account has no password of its own and no other way in) | My account, ways in, unlink |
| `DELETE /api/v1/me` | signed in | `{"password"}` | `{"deleted": login_id}`: the account goes with its plays, DJ card and picture, and its card stops logging in | `400 bad_request`, `400 refused` (the server's only enabled admin), `403 wrong_password`, `429 too_many_tries` | My account, Security, delete the account |

### Records

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/plays` | signed in | `?everyone=1`, `?records=1` | `{"plays", "total"}`: your 50 newest cleared stages, or the server's with `everyone`, and how many there are in all. Each play has `before` (the player's best on its chart before it, null before their first play of the chart), `new` (it beat that best: NEW) and `gain` (by how much). With `records`, `{"plays"}`: the server's 50 newest records, plays that beat their player's best on a chart (a first play never does) | | Home: your recent plays, recent plays on this server, new records |
| `GET /api/v1/rankings` | signed in | `?mode=` (0 to 255, 0 is STAR; without it, the first mode played), `?by=` (`total`, `best30`, `week` or `month`) | one mode's ranking (below). By `total`, each player's best scores added up; by `best30`, the average of each player's 30 best charts (charts not cleared count as 0; `charts` is how many of the 30); by `week`, this week's totals (from its Monday at midnight on the server's clock), with `start` (the week's first moment); by `month`, this calendar month's totals on the server's clock, with `start` (the month's first moment) and `past` (the first three of each of the 12 months before it that anybody played in, `[{"start", "rows"}]`, newest first) | `400 bad_request` | Rankings; Home, top DJs (the first five rows by total) |
| `GET /api/v1/rankings/levels` | signed in | | `{"rows"}`: the ranking by level, then the experience in it (the Platinum Crew service's DJ title ranking): every enabled player with experience, highest first, each with `place` (equal experience shares one), `player`, `dj_name`, `icon` (their DJ card's), `exp`, `level`, `level_start` and `next_level` (as a DJ card has them, below); none before the server read its owner's game files | | Rankings, Level |
| `GET /api/v1/rankings/songs` | signed in | `?mode=` (as the rankings), `?pattern=` (1 to 4, 1 when not given; CLUB has none, its answer's `pattern` is 0), `?q=` | `{"mode", "name", "modes", "pattern", "songs", "total"}`: each song's podium on that pattern of the mode (the Platinum Crew service's ranking by song), the most played song first as `GET /api/v1/songs` lists them, each song with its `level` on this chart and `places`, its first three players by their best (`[{"place", "player", "dj_name", "icon", "score", "at"}]`; equal scores: the earlier play first); for CLUB (`mode` 2), each DJ set's; songs nobody cleared on it are left out, `q` narrows them as the songs' Find does, `total` counts them before it | `400 bad_request` (a mode or a pattern that cannot be one) | Rankings, By song |
| `GET /api/v1/songs` | signed in | `?q=`, `?kind=` (`songs` or `sets`) | `{"songs", "total"}`: every song with its plays, players, best score and whether it has a jacket (`jacket`), the most played first; with `kind=sets`, CLUB's DJ sets in their place, each with its `stages` and the `number` its plays have (100000 and the set's own); with `q`, only those whose title or composer has it in any case, or whose number it is. `total` counts every song (or set) | `400 bad_request` (another `kind`) | Songs, its CLUB sets and its Find |
| `GET /api/v1/songs/{number}` | signed in | | one song's boards, one per chart (below), or a CLUB set's board | `404 unknown_song` (no song of that number, or no number) | A song, a CLUB set |
| `GET /api/v1/songs/{number}/jacket.png` | signed in | | the song's jacket or the CLUB set's picture (PNG), read from its owner's game files | `404 not_found` | Songs and a song (`/jackets/{number}.png`) |
| `GET /api/v1/djs/{player}` | signed in | | a player's records (below): `dj_card`, counts, best scores, recent plays, `activity` (stages per week for 12 weeks, per mode, most played songs, sessions, seconds played) and `places`, their place in each mode's ranking by total (`[{"mode", "mode_name", "place", "of"}]`), `modes`, what they did in the crew modes (`races` won and lost, `missions`, how many they cleared, `clears`, the newest of their clears, and `clears_all`, how many there are), `picture`, how many pictures they have had (0 without one), `crew`, the crew they are in (`{"crew", "name", "emblem", "role"}`, null outside one), and `invite_to`, the caller's own crew (`{"crew", "name", "emblem"}`) when the caller leads one that may invite this player now (the player in no crew, not invited by it, not declining it lately, the crew not full), else null | `404 unknown_player` (no player of that number, or no number) | A DJ (`/dj/{player}`), Invite to the crew |
| `GET /api/v1/djs/{player}/picture.png` | signed in | | a player's picture (PNG, 256 × 256) | `404 not_found` (none, or a disabled account's) | A DJ, My account (`/pictures/{player}.png`) |
| `GET /api/v1/cabinets` | signed in | `?all=1` (an admin's) | the cabinets connected now: `{"cabinets": [{"player"}]}`, `player` the DJ name on each (null when free); an admin's token also gets each one's `address`, `version` and `login_id`. With `all`, every cabinet seen: `id`, `host`, `name`, `version`, `first_seen`, `last_seen`, `sessions`, `plays`, `connected`, `player` | `403 admin_only` (`all` with a player's token), `403 read_only` (`all` with a read-only token) | Home, cabinets; Admin, cabinets |

### Crews

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/crew_emblems` | signed in | | a crew emblem's choices this server has pictures for: `{"plate": [{"number", "grade"}], "pattern": [...]}`, read from its owner's game files with the DJ cards (pattern 0 is none, the plate alone); empty lists before | | A crew, its emblem |
| `GET /api/v1/crew_emblems/{kind}/{number}.png` | signed in | `kind`: `plate` or `pattern` | one choice's picture (PNG) | `404 not_found` | A crew, its emblem |
| `GET /api/v1/crews` | signed in | | `{"crews"}`: every crew by name, each with `crew` (its number), `name`, `emblem`, `members`, `members_most`, `points`, `week` (this week's points), `created_at` and `leader` (`{"player", "dj_name"}`, and `login_id` for an admin's token) | | Admin, crews |
| `POST /api/v1/crews` | signed in | `{"name"}` | `201` with the crew made (a crew, below), led by the caller | `400 bad_request`, `400 refused` (a name of 1 to 10 characters the game can show, a name taken in any letter case, a caller in a crew already) | CREW, make the crew |
| `GET /api/v1/crews/{crew}` | signed in | | a crew (below) | `404 unknown_crew` | A crew (`/crews/{crew}`) |
| `DELETE /api/v1/crews/{crew}` | signed in | | `{"disbanded", "name"}`: the crew's number and name; its members, invites and points go with it | `403 not_leader`, `404 unknown_crew` | A crew, disband (the leader), or the admin's crew page |
| `GET /api/v1/crews/{crew}/races` | signed in | `?per=` (rows a page, 1 to 200; without it 6, as the crew's page shows them), `?page=` (1 the newest) | `{"crew", "won", "lost", "races", "page", "newer", "older", "last_page", "past"}`: how many races its members won and lost in all, and a page of them, newest first (a race, below) | `400 bad_request`, `404 unknown_crew` | A crew, crew races |
| `POST /api/v1/crews/{crew}/join` | signed in | | the crew the caller joined on its waiting invite; their other invites go | `400 refused` (a full crew, a caller in a crew already), `404 unknown_crew`, `404 unknown_invite` | CREW, accept |
| `POST /api/v1/crews/{crew}/invites` | signed in | `{"player"}` (a DJ's account number) | `201` with the crew and its invites: the invite waits seven days | `400 bad_request`, `400 refused` (a DJ in a crew, invited already, declining this crew less than seven days ago; a full crew; twenty invites waiting), `403 not_leader`, `404 unknown_crew`, `404 unknown_player` | A crew, invite; a DJ's page, invite |
| `DELETE /api/v1/crews/{crew}/invites/{player}` | signed in | | the crew, the invite taken back (the leader's, or an admin's) | `403 not_leader`, `404 unknown_crew`, `404 unknown_invite` | A crew, invited, cancel |
| `POST /api/v1/crews/{crew}/leader` | signed in | `{"player"}` (a member's account number) | the crew with its new leader; the leader before stays a member | `400 bad_request`, `400 refused`, `403 not_leader`, `404 unknown_crew`, `404 unknown_member` | A crew, make leader |
| `DELETE /api/v1/crews/{crew}/members/{player}` | signed in | | the crew without the member; their points stay with it | `400 refused` (the leader), `403 not_leader`, `404 unknown_crew`, `404 unknown_member` | A crew, remove |
| `POST /api/v1/crews/{crew}/name` | signed in | `{"name"}` | the crew renamed | `400 bad_request`, `400 refused` (the name's rules), `403 not_leader`, `404 unknown_crew` | A crew, rename |
| `POST /api/v1/crews/{crew}/emblem` | signed in | `{"plate", "pattern"}` (either; numbers from `GET /api/v1/crew_emblems`) | the crew with its emblem | `400 bad_request`, `400 refused` (a number without a picture), `403 not_leader`, `404 unknown_crew` | A crew, emblem |
| `GET /api/v1/crews/{crew}/points` | admin | `?per=` (rows a page, 1 to 200; without it 10, as the admin's crew page shows them), `?page=` (1 the newest) | `{"crew", "points", "ledger", "page", "newer", "older", "last_page", "past"}`: `points` in all (`total`) and this week (`week`), and a page of its ledger, newest first: `at`, `account_id`, `dj_name` and `login_id` (null: an admin's change, or a deleted player's), `points`, `max_points` (the crew MAX points the game counted), `source` (`game`, `server`: the server's own count by the game's table, or `admin`) and `note` (an admin's reason); `newer` and `older` whether there are pages either side, `last_page` the last there is and `past` whether `page` is beyond it (a page kept while plays were reset, which takes the rows they earned) | `400 bad_request` (a `per` or a `page` that cannot be read), `404 unknown_crew` | Admin, a crew, crew points |
| `POST /api/v1/crews/{crew}/points` | admin | `{"add", "reason"}` (`add` -1,000,000 to 1,000,000, not 0; below 0 takes) | the crew with its points | `400 bad_request`, `400 refused` (a reason of 1 to 120 characters on one line; a crew left below 0), `404 unknown_crew` | Admin, a crew, add points |
| `POST /api/v1/crews/{crew}/members_most` | admin | `{"most"}` | the crew holding 1 to 100 members | `400 bad_request`, `400 refused` (fewer than it has), `404 unknown_crew` | Admin, a crew, members limit |
| `GET /api/v1/me/invites` | signed in | | `{"invites"}`: the caller's waiting invites, newest first, each with `crew`, `name`, `emblem`, `members`, `members_most`, `by` and `by_name` (who asked) and `at` | | CREW, invites |
| `DELETE /api/v1/me/invites/{crew}` | signed in | | `{"declined"}`: the crew's number; it cannot invite the caller again for seven days | `404 unknown_crew`, `404 unknown_invite` | CREW, decline |
| `DELETE /api/v1/me/crew` | signed in | | `{"left"}`: the crew's number; the caller's points stay with it | `400 refused` (no crew; the leader hands it over first) | A crew, leave the crew |
| `GET /api/v1/djs` | signed in | `?q=` (words of a DJ name, any letter case) | `{"djs"}`: the enabled DJs whose name has them, at most 20, by name, each with `player`, `dj_name`, `icon`, `level`, `crew` (its badge, null outside one) and, for a leader's token, `cannot`: why their crew cannot invite this DJ now (`in_crew`, `invited`, `declined`) or null | | A crew, find a DJ |
| `GET /api/v1/rankings/crews` | signed in | `?by=` (`total`, `week`) | `{"by", "start", "rows"}`: every crew by its points (`total`), or the crews that earned points this week (`week`, from `start`, its Monday at midnight on the server's clock; null for the total), each row with `place` (equal points share one), `crew`, `name`, `emblem`, `points`, `members`, `members_most` and `created_at` | `400 bad_request` | Rankings, CREWS |

### Missions

CREW CHALLENGE's missions, in sets. The server makes the first ones from its song list by itself, and each Monday one for
the week and the crews' three; an admin hides any of them and adds sets of their own. A set is named by its `key`: the
server's own by a name (`warm_up`, `weekly`, `crew`), an admin's by `admin_` and a number.

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/missions` | signed in | | `{"week", "level", "crew", "crew_bonus", "sets"}`: the sets in the game now as the caller finds them, in the game's order (below) | | CREW, missions (`/crews/missions`) |
| `GET /api/v1/mission_sets` | admin | | `{"sets", "players", "clears_week"}`: every set as an admin sees it (below), the hidden, the past and the coming too, how many players cleared a mission, and this week's clears | | Admin, missions |
| `POST /api/v1/mission_sets` | admin | `{"kind", "title", "words", "level", "picture", "starts", "ends"}`: `kind` is `challenge`, `special` (in the game from `starts` until `ends`, both needed) or `crew`; `title` one line of at most 24 letters or 14 of Hangul; `words` what the game shows on two lines of at most 50 letters or 29 of Hangul, broken at a space; `level` 1 (when not sent) to 99; `picture` 1 (when not sent) to 10 | `201` with the set, hidden until it is shown | `400 bad_request`, `400 refused` | Admin, missions, new set |
| `GET /api/v1/mission_sets/{key}` | admin | | one set | `404 unknown_mission` | Admin, a set |
| `POST /api/v1/mission_sets/{key}` | admin | any of `{"title", "words", "level", "picture", "starts", "ends"}` | the set; its kind stays | `400 bad_request`, `400 refused` (also one of the server's own), `404 unknown_mission` | Admin, a set, save |
| `DELETE /api/v1/mission_sets/{key}` | admin | | `{"removed": key}`: its missions go with it, the players' clears stay | `400 refused` (one of the server's own), `404 unknown_mission` | Admin, a set, remove |
| `POST /api/v1/mission_sets/{key}/shown` | admin | `{"shown"}`, true or false | the set; a game that is on has it from its next login | `400 bad_request`, `404 unknown_mission` | Admin, missions, in the game |
| `POST /api/v1/mission_sets/{key}/copy` | admin | | `201` with a new set of an admin's that has all this one has, hidden until it is shown | `400 refused`, `404 unknown_mission` | Admin, a set, copy |
| `POST /api/v1/mission_sets/{key}/missions` | admin | `{"title", "stages", "needs", "first", "again", "people"}` (a mission, below) | `201` with the set, the mission at its end | `400 bad_request`, `400 refused`, `404 unknown_mission` | Admin, a set, add a mission |
| `POST /api/v1/mission_sets/{key}/missions/{mission}` | admin | `{"title", "stages", "needs", "first", "again", "people"}`, all of it as it is to be | the set with the mission made anew in its place, under a new `id` and `number` (the clears of the one before stay that one's; a new title alone keeps both) | `400 bad_request`, `400 refused`, `404 unknown_mission` | Admin, a set, edit |
| `DELETE /api/v1/mission_sets/{key}/missions/{mission}` | admin | | the set without the mission; the players' clears stay | `400 refused`, `404 unknown_mission` | Admin, a set, remove a mission |
| `GET /api/v1/mission_pictures` | signed in | | `{"numbers", "pictures"}`: the numbers of the game's pictures a set may have, and whether this server has the pictures themselves (read with the song list) | | Admin, a set's picture |
| `GET /api/v1/mission_pictures/{number}.png` | signed in | `number`: one of those | the picture (PNG) | `404 not_found` | Crew, Missions |
| `GET /api/v1/mission_songs` | admin | | `{"songs"}`: the songs a stage is picked from, by title, each with `song`, `title`, `composer`, `jacket` (whether there is a picture) and `levels`, POP's level on each of the four patterns (0: no such chart) | | Admin, a mission, pick a song |

### Downloads

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/download` | signed in | | `{"installer", "address", "file", "game_port", "site", "releases"}`: the installer's `size`, `at` (when it was put there) and `version` (null when the file has none), or null without an installer; the address the launcher asks for, and the name the installer comes under, both from the address the call came to; this server's game port, and the players' site's address (the owner's chosen one, else the one the call came to), which the page's QR code opens; and `releases`, the project's newest release, where the launcher comes from when the server hands out none | | Download |
| `GET /api/v1/download/windows` | signed in | | the installer with this server's address on its end, so the launcher it installs starts on this server, named after that address | `404 no_installer` | Download, the button |

### The admin's players

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/players` | admin | `?sort=` (`id`, `dj`, `last`, `played`, `days` or `plays`; `id` when not given), `?order=` (`asc` or `desc`) | `{"players", "sort", "order", "days_from"}`: every account as `GET /api/v1/me` gives one, with `disabled`, `last_login`, `last_play` (null: never), `plays` (every stage it cleared) and `days`, its stages each day of the last 14 (oldest first, today last), sorted by the column `sort` names (`last` the last login, `played` the last play, `days` the 14 days' sum) in its first order (names from A, times and counts from the highest) or `order`'s; `days_from` is the first day's start | | Admin, players |
| `GET /api/v1/players.csv` | admin | | every account as CSV (UTF-8 with its mark, times in ISO 8601 with the server's offset): `login_id`, `dj_name`, `admin`, `disabled` (1 or 0), `last_sign_in`, `last_play`, `plays`, `plays_14_days` | | Admin, players, CSV |
| `POST /api/v1/players` | admin | `{"login_id", "password", "dj_name", "is_admin"}` (`is_admin` `true` or `false`, `false` when not sent), `?lang=` | `201` with the account made, its `password` (made by the server when none is sent: 8 letters and digits) and `message`, the message to send the player: the address the call came to, the ID, the password and the steps. The password shows this once | `400 bad_request`, `400 refused` (the rules for an ID, a password and a DJ name; an ID taken) | Admin, make an account |
| `POST /api/v1/players/{login_id}/password` | admin | `?lang=` | `{"login_id", "password", "message"}`: a new password (and card) made by the server, and the message to send | `404 unknown_player` | Admin, new password |
| `POST /api/v1/players/{login_id}/dj_name` | admin | `{"dj_name"}` | `{"login_id", "dj_name"}` | `400 bad_request`, `400 refused` (1 to 8 characters), `404 unknown_player` | Admin, rename |
| `POST /api/v1/players/{login_id}/admin` | admin | | `{"login_id", "is_admin": true}`: the account opens the admin pages too | `404 unknown_player` | Admin, give admin rights |
| `DELETE /api/v1/players/{login_id}/admin` | admin | | `{"login_id", "is_admin": false}` | `400 refused` (the only enabled admin keeps the rights), `404 unknown_player` | Admin, take admin rights |
| `POST /api/v1/players/{login_id}/disable` | admin | | `{"login_id", "disabled": true}`: the account cannot log in at the cabinet or sign in, and leaves the rankings | `400 refused` (the only enabled admin stays enabled), `404 unknown_player` | Admin, disable |
| `POST /api/v1/players/{login_id}/enable` | admin | | `{"login_id", "disabled": false}`: a ban is a disable with a reason, so this lifts a ban too | `404 unknown_player` | Admin, enable |
| `GET /api/v1/players/{login_id}/identities` | admin | | the player's ways in as `GET /api/v1/me/identities` gives them, each with its `subject` and `dn` (a directory's) too, and `admin_from` (the provider whose admin groups give the right, null: the admin pages'), `blocked_by` (the provider blocking the account, or null) and `held` (waiting to be let in) | `404 unknown_player` | Admin, player, ways in |
| `POST /api/v1/players/{login_id}/identities` | admin | `{"provider", "subject"}`: a directory and a person's stable ID there (`POST /api/v1/server/sign_in/providers/{key}/find` gives it) | the player's ways in, that person linked once the directory says they are there | `400 bad_request`, `400 refused` (an OpenID Connect provider: its people are linked through an invitation; nobody of that ID), `404 unknown_player`, `404 unknown_provider`, `409 linked`, `503 provider_unreachable` | Admin, player, link to a directory person |
| `DELETE /api/v1/players/{login_id}/identities/{id}` | admin | | the player's ways in, that one gone | `404 unknown_player`, `404 unknown_identity`, `409 last_way_in` | Admin, player, unlink |
| `POST /api/v1/players/{login_id}/let_in` | admin | | the player, let in: an account a provider's first sign-in made to wait for an admin | `404 unknown_player`, `409 not_held` | Admin, player, let in |
| `POST /api/v1/players/{login_id}/home_provider` | admin | `{"provider"}`: a key, or null | the player: the provider whose standing the account lives by (its block disables the account, and lifts by itself), or none | `400 bad_request`, `404 unknown_player`, `404 unknown_provider` | Admin, player, home provider |
| `POST /api/v1/players/{login_id}/admin_from` | admin | `{"provider"}`: a key, or null | the player: where the admin right comes from, a provider's admin groups (read again at each sign-in through it and each standing check) or null (the admin pages'; giving or taking the right there sets null too) | `400 bad_request`, `404 unknown_player`, `404 unknown_provider` | Admin, player, admin right |
| `DELETE /api/v1/players/{login_id}` | admin | | `{"deleted": login_id}`; the account's plays go with it | `400 refused` (your own account), `404 unknown_player` | Admin, delete |
| `DELETE /api/v1/players/{login_id}/plays` | admin | | `{"login_id", "plays", "kept_as"}`: the player's plays go (`plays`, how many), after a backup of the database (`kept_as`, a backup of the kind `reset`); the account, its DJ card and its settings stay | `404 unknown_player`, `503 interrupted` (the database server ended the change before it was kept: nothing was changed, the same call again works) | Admin, players, reset plays |
| `DELETE /api/v1/plays` | admin | | `{"plays", "kept_as"}`: every player's plays go, after a backup of the database, as for one player | `503 interrupted` (as for one player) | Admin, players, reset every play |
| `GET /api/v1/players/{login_id}` | admin | | one player as their page shows them (below) | `404 unknown_player` | Admin, a player (`/admin/players/{login_id}`) |
| `POST /api/v1/players/{login_id}/max_points` | admin | one of `{"amount"}` (the balance, 0 to 999999), `{"add"}` (added, below 0 taken, kept within 0 to 999999) or `{"unlimited"}` (true or false); two at once answer `400 bad_request` | the player (below). MAX points are the game's currency: the game shows the balance beside the DJ name on the song select from the next card login, adds what each session earns (the server keeps what the game reports, at most 4,000 a login), and with `unlimited` shows 999999 | `400 bad_request`, `400 refused`, `404 unknown_player` | Admin, a player, MAX points |
| `POST /api/v1/players/max_points` | admin | `{"add", "login_ids"}`, `login_ids` a list of IDs (without it: every player) | `{"players"}`: how many balances changed, each kept within 0 to 999999 | `400 bad_request`, `400 refused`, `404 unknown_player` | (programs: MAX points for many players) |
| `POST /api/v1/players/{login_id}/level` | admin | `{"level"}`, 1 to the game's last (99) | the player: the game shows that level from the next card login, and it grows from there as they clear stages (`exp_extra`, the change on top of `exp_plays`) | `400 bad_request`, `400 refused` (no table of levels before the song list is read), `404 unknown_player` | Admin, a player, level |
| `DELETE /api/v1/players/{login_id}/level` | admin | | the player, the level of their cleared stages again | `404 unknown_player` | Admin, a player, back to the level of their plays |
| `POST /api/v1/players/{login_id}/ban` | admin | `{"reason"}`, one line of 1 to 120 characters | the player, banned: the game refuses their card, the site and the launcher their sign-in (telling them the reason), and they leave the rankings. Their sign-ins on the site, their sign-in tokens and their named tokens end at once, as a new password ends them; the card number stays. A ban is a disable with a reason: `POST .../enable` lifts it too | `400 bad_request`, `400 refused` (a reason's rules, the only enabled admin), `404 unknown_player` | Admin, a player, ban |
| `DELETE /api/v1/players/{login_id}/ban` | admin | | the player, enabled again (one disabled before the ban too): their card logs in again, and they sign in anew (what the ban ended stays ended) | `404 unknown_player` | Admin, a player, lift the ban |
| `POST /api/v1/players/{login_id}/dj_card` | admin | any of `{"icon", "plate", "pattern", "comment", "skin"}` | the player with their card, by the rules of `POST /api/v1/me/dj_card` | `400 bad_request`, `400 refused`, `404 unknown_player` | Admin, a player, DJ card |
| `DELETE /api/v1/players/{login_id}/picture` | admin | | the player, without their picture | `404 unknown_player` | Admin, a player, remove the picture |
| `POST /api/v1/players/{login_id}/card` | admin | | the player, moved to a new card as `POST /api/v1/me/card` moves one (their old card in `old_cards`) | `404 unknown_player` | Admin, a player, new card |

### The admin's sign-in

The Sign-in tab's calls: the server's sign-in providers (OpenID Connect providers and LDAP directories) and the
admins' invitations. A provider is a set of settings (its kind and fields, `signin.<key>.<field>`, kept as every other
setting is: a secret in `secrets.json` alone and never given back, only whether it is set; a field the environment
gives is the deployment's, `409 fixed` here). A change takes effect at once. In every answer a provider is `{"key",
"kind", "name", "enabled", "state", "problem", "missing", "fields", "people", "last_sign_in", "addresses"}`: `state`
one of `ready`, `missing` (the fields in `missing` are still needed) and `problem` (its client could not be made:
`problem` says why), `waiting` how many accounts it made wait for an admin to let them in, `last_check` its last
standing check in this run of the server (`{"at", "ran"}`, `ran` as `.../check` answers; null before one), `fields`
each of its kind's fields as the Server tab's settings are given (`key`, `value` or `set`, `source`, `fixed_by`,
`editable`), `people` how many people are linked through it, `last_sign_in` the last sign-in through it, and, for an
OpenID Connect provider, `addresses`: `back`, where it sends the browser back (its client's redirect address), and
`logout`, where it sends back-channel logouts. The change log names the fields, never a value.

A provider's TLS is every outgoing connection's ([server.md](server.md#trusted-authorities)): its fields `tls` (`off`,
`prefer`, `on`, `verify`, the default), `tls_ca` (its own authority's file; the older `ca_file` is still read),
`tls_cert` (a client certificate's PEM, given back as its facts) and `tls_key` (its key, a secret), the two kept
only together and only when the key is the certificate's (`400 refused` otherwise). An `ldaps://` address is LDAPS,
an `ldap://` one StartTLS (`prefer`: when the directory offers it), and `off` takes neither an `ldaps://` nor an
`https://` address. Its answer's `tls` says what they make of it: `{"mode", "how", "trusted", "ca_file", "client",
"problem", "failure"}`, `how` one of `https` and `plain` (an OpenID Connect provider) or `ldaps`, `starttls`,
`starttls_offered` and `plain` (a directory, by its first address), `trusted` how many authorities the server trusts
beside the system's, `client` the client certificate's `{"subject", "not_after"}`, `problem` TLS that cannot be made
(`{"code", "error"}`) and `failure` its last failure to reach the provider in this run (`{"at", "reason", "code",
"host", "error"}`), `code` db/tls.py's: `unknown_authority`, `expired`, `not_yet_valid`, `name_mismatch`,
`revoked`, `client_cert_required`, `client_cert_refused`, `key_mismatch`, `unreadable` or `other`.

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/server/sign_in` | admin | | `{"fixed_by", "providers"}`: the providers in their order, and the variable that fixes the list when the deployment gives it (null otherwise) | | Admin, sign-in |
| `PATCH /api/v1/server/sign_in` | admin | `{"order"}`: every provider's key, each once | the tab as `GET` gives it, in the new order (the sign-in pages' keys, and the order the form tries the directories in) | `400 bad_request`, `400 refused` (not every key once), `409 fixed` | Admin, sign-in, order |
| `POST /api/v1/server/sign_in/providers` | admin | `{"key", "kind", "fields"}`: a key of a small letter, then small letters, digits and dashes (32 at most), `kind` `oidc` or `ldap`, any of the kind's fields | `201` with the provider | `400 bad_request`, `400 refused` (a key taken or not one, a field of the other kind, a value refused), `409 fixed` (the deployment gives the list) | Admin, sign-in, add |
| `GET /api/v1/server/sign_in/providers/{key}` | admin | | the provider | `404 unknown_provider` | Admin, sign-in |
| `PATCH /api/v1/server/sign_in/providers/{key}` | admin | `{"fields"}`: `{field: value}`, `null` takes one back to its default | the provider | `400 bad_request`, `400 refused`, `404 unknown_provider`, `409 fixed` | Admin, sign-in, change |
| `DELETE /api/v1/server/sign_in/providers/{key}` | admin | | `{"removed": key}`; the links of its people to their accounts stay (a provider put back under the same key has them) | `404 unknown_provider`, `409 fixed` | Admin, sign-in, remove |
| `POST /api/v1/server/sign_in/providers/{key}/test` | admin | | `{"ok": true, "ms", "said"}`: what the provider says of itself now (an OpenID Connect provider: its issuer, algorithms, PKCE, back-channel logout, offline tokens and keys; a directory: the address that answered, TLS, the service account, what it is and how many people match under the base); or `{"ok": false, "error", "reason"}`, `error` one of `missing`, `problem`, `network`, `tls`, `answer`, `busy` and `paused`, a TLS failure with `tls_problem` (its code) and `host` (the name connected to) | `404 unknown_provider` | Admin, sign-in, Test |
| `POST /api/v1/server/sign_in/providers/{key}/test_person` | admin | `{"name", "password"}` | `{"ok": true, "person"}`: what signing in would make of the directory's person, nothing made: `{"subject", "name", "dn", "groups", "allowed", "admin", "login_id", "dj_name", "linked_to"}` (the ID and DJ name a first sign-in would get, the account they are linked to or null); or `{"ok": false, "error", "reason"}`, `error` one of `wrong`, `disabled`, `outside`, `network`, `tls`, `answer`, `busy` and `paused`, `reason` the directory's own words | `400 bad_request`, `400 refused` (an OpenID Connect provider: its person is tried in the browser), `404 unknown_provider` | Admin, sign-in, Test a person |
| `POST /api/v1/server/sign_in/providers/{key}/find` | admin | `{"name"}` | `{"people"}`: up to 10 of the directory's people the name finds, each as `test_person` gives one | `400 bad_request`, `400 refused` (an OpenID Connect provider's people are linked through an invitation), `404 unknown_provider`, `503 provider_unreachable` | Admin, player, link to a directory person |
| `POST /api/v1/server/sign_in/providers/{key}/check` | admin | | `{"ok", "blocked", "ended", "lifted", "skipped", "unreachable"}`: the provider's standing check run now, how many of its people are in good standing, blocked here (their home provider's), whose way in ended (another provider's), let back in, not asked (no offline token kept) and not answered for | `404 unknown_provider` | Admin, sign-in, check now |
| `POST /api/v1/server/sign_in/providers/{key}/find_groups` | admin | `{"name"}` | `{"groups": [{"dn", "name"}]}`: up to 10 of the directory's groups whose name has the words given, found under the groups' base (the people's when none is given), to pick the groups that may sign in or have admin rights | `400 bad_request`, `400 refused` (an OpenID Connect provider: its groups are the names its groups claim carries), `404 unknown_provider`, `503 provider_unreachable` | Admin, sign-in, who may sign in |
| `POST /api/v1/server/sign_in/test` | admin | `{"kind", "fields"}` | a provider not kept yet tried with the fields given, as `.../test` answers it; nothing is kept, its client certificate and key written for the try alone (the check of a new sign-in service's sheet) | `400 bad_request`, `400 refused` (a kind that is neither) | Admin, sign-in, add a sign-in service |
| `GET /api/v1/server/invitations` | admin | | `{"invitations": [{"id", "provider", "player", "login_id", "note", "made_by", "made_at", "expires_at", "used_at"}]}`, the newest first: open, used and past; `player` and `login_id` the account one links (null: a new account) | | Admin, players, invitations |
| `POST /api/v1/server/invitations` | admin | any of `{"provider", "login_id", "note"}`: the provider it works with (none: any that serves the players' site), the account it links (none: a new account), who it is for (up to 60 characters) | `201` with the invitation, its `link` (the players' site's `/invite/...`, which only this answer has) and `svg`, the link's QR code; it works once, a week for a new account and a day to link an existing one (whoever uses that link owns the account's way in) | `400 bad_request`, `400 refused` (a note too long), `404 unknown_provider`, `404 unknown_player` | Admin, players, invite one person |
| `POST /api/v1/server/invitations/{id}/link` | admin | | the invitation with a new `link` and its `svg`, its time counted again from now; the old link stops working (the server keeps a link's secret as a hash alone, so a link is shown once) | `404 unknown_invitation` (none open of that id) | Admin, sign-in, invitations, new link |
| `DELETE /api/v1/server/invitations/{id}` | admin | | `{"revoked": id}` | `404 unknown_invitation` (none open of that id) | Admin, players, invitations |

### The admin's cabinets, status, notice and logs

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `POST /api/v1/cabinets/{id}/name` | admin | `{"name"}`, up to 32 characters (empty: its address again) | `{"cabinets"}`: every cabinet, as `GET /api/v1/cabinets?all=1` | `400 bad_request`, `400 refused` (a name past 32 characters), `404 unknown_cabinet` | Admin, cabinets, name |
| `GET /api/v1/launchers` | admin | | the launchers that signed in to this server's API since it started, the one heard last first: `{"launchers": [{"address", "version", "login_id", "dj_name", "player", "first_seen", "last_seen", "calls", "now"}], "anonymous": {"count", "now"}, "since", "now_seconds"}`. A launcher names itself in each call (`User-Agent: openDMT3-launcher/<version>`); only a signed call makes a row (its account: `login_id`, `dj_name`, `player`), since any program can send that name: the calls without a sign-in are `anonymous`, how many addresses sent them in the last day (`count`, an IPv6 /64 as one, 256 at most) and within `now_seconds` (`now`). `now` of a row: heard within `now_seconds` (600). Kept in the server's memory (a restart starts again), at most 256 rows, each for a day after it was last heard; an admin's read-only token may ask it | `403 admin_only` | Admin, cabinets, launchers |
| `GET /api/v1/server` | admin | `?lang=` | version, start time, connected cabinets, accounts, plays, players, sessions and time played today, in 7 days and in 30 days, database size, last backup, `maintenance` (whether it is on), and `look`, what may want a look (each only while it is so): `[{"key", "values", "href", "text"}]`, `key` one of `backup` (none in 7 days), `songs` (no song list), `installer` (none to hand out) and `accounts` (every account but yours disabled), `href` the page that fixes it, and `song_list`, the Song list card: `songs`, `jackets` and `cards`, each `{"count", "at"}` (`at` when it was last read, or null; the cards' `count` is `{"icon", "plate", "pattern"}`), `missing`, `[{"part", "why", "key"}]` for each part with nothing in it or not read the last time (`why` the last reading's reason as a sentence, `key` its words' key, or null), `read_at`, `source` (where the last reading came from: `{"from", "path", "made"}`, `from` one of `folder`, `archive` and `file`, `made` when a song list was saved), `read_again` (whether the server was given client data to read again), `folder` and `command`, the command that imports it on the server PC; `hours`, when players play: `{"days": 30, "grid", "most"}`, `grid` 7 rows (Monday first) of 24 counts, the stages cleared in each hour of the server's clock over the last 30 days; and `runner`, who started the server: `{"kind", "can", "commands", "asked", "can_stop", "command", "stopping"}`, `kind` one of `python` (the server's own command), `standalone` (the server's program, `opendmt3-server`), `launcher`, `docker` (Docker Compose), `kubernetes` (a cluster, the Helm chart's; its `commands` the helm and kubectl ones with the release's names), `container` (a container started by hand; Docker's own commands by its name) and `other`, `can` what these pages can ask it (`stop`, `restart`, `remove`), `commands` the commands that do the rest on the server PC (`start`, `stop`, `restart`, `remove`, `remove_data`; null where there is none; in a container started by hand and on a cluster also `installer`, the command that puts the Download page's installer in place, and `address`, the address players reach: on a cluster the chart's `siteAddress`, in a container started by hand the `docker run` option the server reads it from), `asked` what it was asked (null before), `command` the stop command; and `first_steps`, as `GET /api/v1/server/first_steps` gives them | | Admin, status |
| `GET /api/v1/server/cache` | admin | `?lang=` | `{"configured", "address", "up", "server", "since", "error", "text", "notes", "away", "command", "note"}`: the cache the services share as the Server tab's Data tile shows it: whether one is set, its address without its password, whether it answers (null before the next start), the server and release that answered (`Redis 7.2.17`, `Valkey 8.1.0`), since when, why not, the tile's words and its notes (what waits for the next start, who set it, and last what a cache is worth with the server's layout: one process keeps its own lists, so a cache adds nothing; with one process a service none is the fastest either, a cache paying after the site starts again or with several processes of a service), `away` while it does not answer (the server reads from the database meanwhile), and under Docker Compose `command` with its `note`: `./dmt3 cache on` (a Valkey beside the server) where there is no cache, `./dmt3 cache off` for the one it set (null elsewhere) | | Admin, server, cache |
| `POST /api/v1/server/cache/test` | admin | `?lang=`, `{"host", "port", "db", "user", "password", "tls"}` (`host` needed) | `{"ok", "name", "version", "checks"}`: the cache tried as the sheet checks it, nothing kept: each check `{"key", "name", "state", "words"}` (`reach`, `sign_in`, `version`, `keys`, `events`; `state` `on`, `bad` or `quiet` for one not tried after a refusal), a refusal's `command` when it has one (the ACL command its admin runs) | `400 bad_request`, `400 refused` | Admin, server, cache |
| `GET /api/v1/server/services` | admin | `?lang=` | `{"layout", "words", "command", "note", "services"}`: how the server's services run, as the Server tab's Network tile shows it: `layout` `one` (one process) or `split` (game, site and admin apart), `words` and `note` in the page's words, `command` the command to the other layout where who runs the server takes one (`./dmt3 layout split` or `./dmt3 layout one` under Docker Compose; null elsewhere), and apart `services`, each `{"key", "lamp", "count", "words"}` (`lamp` `on` while a process of it is here and listening, else `bad`; `count` its processes) | | Admin, server, Network |
| `GET /api/v1/server/settings` | admin | | `{"groups", "restart", "database"}`: every setting of the server by group (`database`, `listeners`, `site`, `metrics`, `server`), each `{"key", "group", "words": {"en", "ko"}, "kind", "source", "applies", "editable"}` with its `value` (a secret's never: `"set": true` or `false` in its place; a database address without its password), `choices` for a choice, `source` where its value comes from (`command line`, `environment`, `file`, `default`), `fixed_by` the flag or the variable that sets it when the deployment gives it (then `editable` is false), `applies` when a change takes effect (`start` or `now`), and `next_start`, the value waiting for the next start (a secret's `{"set"}`); `restart`, whether any waits; `database`, the database as it runs: `kind`, `address` (no password), and SQLite's `path` and `bytes`, or a server's `host`, `port`, `name`, `user`, `tls`, `pool` and `password` (`{"set"}`) | | Admin, server, settings |
| `PATCH /api/v1/server/settings` | admin | `{"changes": {key: value}}`, the keys `GET` gives (`null` takes a value away: its default again) | the settings as `GET` gives them, with `waiting`, the keys that wait for the next start; kept in the data folder's `settings.json`, a secret in `secrets.json` (both its owner's alone); the change log names the keys, never a value | `400 bad_request` (no `changes`), `400 refused` (an unknown key, or a value it refuses: the message says which and why), `409 fixed` (the command line or the environment gives it, or it is the deployment's alone: the message names the flag or the variable) | Admin, server, change a setting |
| `POST /api/v1/server/settings/test` | admin | `{"database": {...}}`: any of `kind` (`postgresql`, `mysql`, `mariadb`), `host`, `port`, `name`, `user`, `password`, `tls` (`off`, `prefer`, `on`, `verify`) and `tls_ca` over the settings a change would keep (a password not given is the one kept) | `{"ok", "kind", "address", "ms", "version", "tls", "tables"}`: the server signed in and answered in `ms` milliseconds, its version, whether the link is encrypted, and that the user made and dropped a table (under a name of its own); or `{"ok": false, "error", "reason"}`, `error` one of `refused` (a sign-in, a database, a right or a TLS refused, or a value the settings refuse), `unsupported` (a server openDMT3 cannot hold its database on: too old, another encoding, no InnoDB), `gone` (no answer from the server) and `busy`, `reason` the server's own words; with `tls_problem` and `host` for a certificate that does not check out; `sign_in_problem` (`password`, `no_database`, `no_access`, `no_access_or_missing` (MySQL and MariaDB say the same of a database not there), `not_allowed`: the server's own code read) with `user` and `name`, and for a database not there `may_make` (whether the account may make it: the flow's Next and the first start then do) and `command`, the one the server's admin runs otherwise (`command` with `no_access` and `no_access_or_missing` too); `no_tables` (`{"right", "command"}`: signed in, but no right to make tables, `right` `public_create` or `create`); `refusal` (`{"code", "values"}`, `code` one of `too_old`, `encoding`, `no_innodb`, with the values its words name: the version and the oldest taken, the encoding and the command); never the password. With `holds` (what the server holds of openDMT3's now, as `GET /api/v1/server/settings/copy` gives it; null with `holds_reason` when it cannot be read) once it answers, and `checks`, the rows the Server tab's flow shows: `[{"key", "state", "words"}]`, `key` one of `reach`, `encryption`, `sign_in`, `write`, `holds`, `version`, `state` one of `on`, `bad`, `wait` (to decide: the target holds data, or a database not there that Next makes), `quiet` (off, or not tried after a failed one), `words` in the caller's language, and on a refusal that carries one, `command`: the one the server's admin runs, which its `words` point to | `400 bad_request` (no `database` object) | Admin, server, database, Test |
| `GET /api/v1/server/trust` | admin | - | `{"authorities", "own"}`: the trusted authorities every outgoing TLS connection trusts beside the system's (the ones added here, then the deployment's `OPENDMT3_TRUST_CA`), each `{"subject", "issuer", "not_before", "not_after", "days_left", "state", "ca", "self_signed", "serial", "serial_ok", "fingerprint", "shown_fingerprint", "source", "by"}` (`state` one of `ok`, `soon`: its last 30 days, `expired`, `not_yet`; `serial` the serial number as text, `serial_ok` false for one of 0 or below, outside RFC 5280, which later versions will not read; `source` `page` or `deployment`, with its variable in `by`); `own`: the connections' own authority files, `{"what", "label", "path", ...}` with the same facts or `error` (`what` the part, `database` or `provider`; `label` the connection's name in it, the database's kind or the provider's name, `null` when the part gives none) | - | Admin, server, Trusted authorities |
| `POST /api/v1/server/trust` | admin | `{"pem": "-----BEGIN CERTIFICATE-----..."}`: one certificate or several | `{"added"}` with `201`: each authority kept with its facts, once checked: a certificate authority (not a server's own), valid now; a bundle is refused whole when one of it is not | `400 bad_request`, `400 not_pem`, `400 not_ca`, `400 expired`, `400 not_yet_valid`, `400 too_large`, `400 no_library` (no cryptography package to read it), `400 bad_serial` (a serial number outside RFC 5280 that this version no longer reads), `409 known` | Admin, server, Trusted authorities, Add |
| `DELETE /api/v1/server/trust/{fingerprint}` | admin | the SHA-256 fingerprint's hex digits, 16 at least (colons may stay) | `{"removed"}`: its facts, no longer trusted | `404 unknown`, `409 fixed` (the deployment's: take it away there) | Admin, server, Trusted authorities, Remove |
| `GET /api/v1/server/settings/copy` | admin | - | `{"from", "to", "holds"}`: the database running now and the one the next start opens (each as `GET /api/v1/server/settings` gives `database`, no password), and what that one holds of openDMT3's now, `{"version", "rows", "tables"}` (`version` null: empty); `holds` null with `reason` when it does not answer | `409 not_now` (the next start opens the database running now) | Admin, server, database, Copy the data |
| `POST /api/v1/server/settings/copy` | admin | `{"replace": false}`, and `"database": {...}` as the Test takes it for a database not kept yet (the Server tab's flow tries the copy before it keeps the change); `?wait=0` | `{"rows", "tables", "backup", "dry_run": true}`: the dry run of the copy the start that switches the database makes: a backup of the database made (and kept in the list), its rows put into the database the next start opens, or the one `database` names (made at this version when empty) and counted on both sides, `[{"name", "source", "target"}]`, then none of them kept. `replace: true` lets the switch replace what the target holds. It runs as a job: the call waits for its end, or with `?wait=0` answers `202` with `{"job"}` at once, to follow at `GET /api/v1/jobs/{id}`. The copy for good is the next start's, before anything is served | `400 bad_request` (`replace` not a boolean, `database` not an object or no database), `400 not_copied` (the copy refused: the backup of another version, counts that differ), `409 not_now` (nothing to copy to, or a copy runs), `409 holds_data` (the target holds openDMT3's data and `replace` is false; its rows by table in `held`), `502 not_copied` (the target failed in the middle) | Admin, server, database, Copy the data |
| `GET /api/v1/server/invite` | admin | `?format=svg` (the QR code itself, `image/svg+xml`) | `{"address", "reached", "svg"}`: the site's address for players (the one the server was given, `--site-address`, else the one this request came to), whether another PC reaches it (not `127.0.0.1` or `localhost`), and its QR code as an SVG picture, dark on white | | Admin, players, invite |
| `GET /api/v1/status/machine` | admin | | the machine now and over the last day: `cores`, `uptime` (seconds, null where not known), `cpu` (percent in use now, null while measuring or where not known), `memory` and `disk` (`{"total", "used"}` in bytes, the disk's `free` too; the disk is the data folder's), `load` (1, 5 and 15 minutes; null on Windows), `since` (when the day's points begin), `every` (seconds a point covers: 300) and `points`, oldest first, at most a day's 288: `[{"at", "cpu", "peak", "memory", "disk", "cabinets"}]` (average and peak processor use, memory and disk in use in percent, cabinets connected), and `disk_parts`, what takes the disk: `[{"part", "bytes"}]`, `part` one of `database`, `backups`, `song_list`, `downloads`, `logs`, `other` (files that are not the server's) and `free` | | Admin, status, resources |
| `POST /api/v1/server/stop` | admin | | `202` with `{"asked": "stop", "delete_data": false, "stopping": true, "runner"}`: the one that started the server is asked to stop it (`runner` as `GET /api/v1/server` gives it), half a second after this answer; the change log says who | `409 not_here` (the server's runner cannot be asked from here: Docker Compose, which starts it again when it ends, a Kubernetes cluster, a container started by hand, the launcher, or a way it cannot tell; the message and `runner.commands` say how), `409 asked_already` (it is doing what it was asked) | Admin, server, stop |
| `POST /api/v1/server/restart` | admin | | `202` with `{"asked": "restart", "delete_data": false, "stopping": true, "runner"}`: the one that started the server is asked to stop it and start it again (the server's own command runs itself again in the same process); `GET /health` answers again once it is back | `409 not_here`, `409 asked_already` | Admin, server, restart |
| `POST /api/v1/server/remove` | admin | `{"delete_data"}` (`false` when not sent) | `202` with `{"asked": "remove", "delete_data", "stopping": true, "runner"}`: the one that started the server is asked to stop it and remove it; with `delete_data` its data folder goes too, after a last copy of the database beside it (`<folder>-last-<time>.sqlite`) | `400 bad_request` (a body that is not `{"delete_data": true or false}`), `409 not_here` (removed by what installed it: `runner.commands.remove` and `remove_data` name the commands), `409 asked_already` | Admin, server, remove |
| `GET /api/v1/jobs` | admin | `?lang=` | `{"jobs"}`: the long jobs (song list imports, restores) of the last hour, newest first, each as `GET /api/v1/jobs/{id}` gives it | | Admin, song list and backups, the progress card |
| `GET /api/v1/jobs/{id}` | admin | `?lang=` | one job: `id`, `kind` (`song_list` or `restore`), `who`, `state` (`running`, `done` or `failed`), `started`, `ended`, `step` (the step it is on, null before the first: one of `steps`), `steps` (the job's steps in order: a song list's import from an upload `check` and `swap`; from a path, what it reads says them at its first step), `all_steps` (every step a job of its kind may go through, in order), `done` and `total` (how far into the step, when it counts: jackets saved, pages copied), `share` (how far the whole job has come, 0 to 1), `details`, `result` (once done: the import's report, or `{"restored", "kept_as"}`), `error` (once failed: `{"code", "message"}`), and in the words asked for `title`, `step_text`, `count_text` and `text` (the step, or how it ended) | `404 unknown_job` (never started, or ended more than an hour ago) | Admin, the progress card |
| `GET /api/v1/server/song_list` | admin | `?lang=` | the Song list tab: `song_list` as `GET /api/v1/server` gives it, `found`, the game's files found on the server PC (`[{"path", "kind", "ready", "line", "key", "values", "text"}]`: `kind` one of `folder`, `archive`, `song list`, `part` and `file`, `line` its one line in English and `text` in the words asked for), `places`, the folders looked in, and `browse`, whether the server shows its PC's other folders (not in Docker, where it sees only the folder kept for it) | | Admin, song list |
| `POST /api/v1/server/song_list` | admin | nothing (the client data the server was given), `{"path"}` (the client data in a folder or an archive, or a song list, on the server PC), or a song list itself as the body (`Content-Type: application/zip`), up to 64 MB; `?wait=0` | `{"song_list", "lines", "job"}`: the song list (with its jackets and the DJ cards) imported, `song_list` as `GET /api/v1/server` gives it, `lines` the reading's own, one per part, and `job` the job's id. The import runs as a job: the call waits for its end, or with `?wait=0` answers `202` with `{"job"}`, the job's id, at once, to follow at `GET /api/v1/jobs/{id}`. A song list is checked as an upload from anyone: only its own names and kinds, sizes capped, its tables' shapes, every picture decoded and encoded again; nothing changes until all of it passed | `400 bad_request` (a JSON body without a path), `400 refused` (the path or the file is not what the server takes; its one line in the message), `404 no_game_folder` (no body, and no client data given: `--game`, in Docker `GAME_DIR`), `409 busy` (another import is going), `409 not_read` (the song list cannot be read; the reason in the message), `413 too_large` (past 64 MB) | Admin, song list, import and upload |
| `GET /api/v1/server/folders` | admin | `?path=` (the top, `/`, when not given) | `{"path", "up", "folders"}`: a folder of the server PC, the one above it (null at the top) and the folders in it by name (hidden ones, and the folder in the client data that holds the game's files, left out) | `400 refused` (a folder the server cannot read, a path with a NUL character) | Admin, song list, another folder |
| `GET /api/v1/server/first_steps` | admin | `?lang=` | `{"shown", "hidden", "steps"}`: a new server's first steps on the Status tab's head, `shown` while one is left and nobody hid them, `hidden` when and by whom they were hidden (`{"at", "by"}`, or null), `steps` in their order, each `{"key", "done", "values", "href", "text"}`: `key` one of `songs` (a song list read; `values.n` its songs), `players` (an account besides the owner's; `values.n` the accounts), `installer` (one the Download page hands out; `values.file`, and where it goes: `values.folder`, or in a container `values.command`) and `launcher` (a launcher signed in or asked since the server started, or a cabinet ever connected; `values.address` the address a launcher asks for, `values.reached` whether other PCs reach it), `href` the page that does it (null where its value is copied), `text` its state in words | | Admin, status, first steps |
| `DELETE /api/v1/server/first_steps` | admin | `?lang=` | the first steps as `GET` gives them, hidden for good (the change log says who); the list to look at says what is left of them | | Admin, status, first steps, Hide |
| `GET /api/v1/notice` | signed in | | `{"notice": {"text", "at"}}`, the line at the top of every page, or `{"notice": null}`; an admin's token also gets `by`, who set it | | The notice on every page |
| `POST /api/v1/notice` | admin | `{"text"}` (empty: cleared) | the notice as `GET` gives it | `400 bad_request`, `400 refused` (one line of up to 200 characters) | Admin, status, notice |
| `DELETE /api/v1/notice` | admin | | `{"notice": null}` | | Admin, status, clear the notice |
| `GET /api/v1/maintenance` | signed in | | `{"on": false}`, or `{"on": true, "at"}` while the server is in maintenance (the game server refuses card logins); an admin's token also gets `by`, who turned it on | | The maintenance line on every page |
| `POST /api/v1/maintenance` | admin | | maintenance on, as `GET` gives it: from now the game server answers every card login as a failed one, while the cabinets online stay connected and a game being played keeps its results; on already, nothing changes | | Admin, status, start maintenance |
| `DELETE /api/v1/maintenance` | admin | | `{"on": false}`: the cabinets log in again | | Admin, status, end maintenance |
| `GET /api/v1/log` | admin | | `{"changes": [{"at", "who", "what"}], "messages": [{"at", "cabinet", "header", "name", "size", "handled", "bytes"}], "counts": {"changes", "messages"}}`: the newest 100 changes and 200 messages, and how many there are in all; `bytes` (the start of the message, in hex) is empty for messages with a handler | | Admin, logs |
| `GET /api/v1/log/plays` | admin | `?player=` (an account number), `?days=` (1, 7 or 30), `?q=` (a word of the song's title, or its number), `?page=` (from 1) | every play the filter leaves, 50 a page, newest first: `{"plays": [{"id", "at", "player", "dj", "login_id", "mode", "mode_name", "song", "title", "pattern", "level", "score", "rank", "combo", "trophy"}], "totals": {"plays", "players", "charts"}, "older", "newer", "page", "people"}`. `totals` counts the plays, players and charts of every page the filter leaves, `older` and `newer` say whether there are older and newer pages, `people` are the accounts to filter by (`id`, `login_id`, `dj_name`) | `400 bad_request` (a value that cannot be read) | Admin, logs, plays |
| `GET /api/v1/log/requests` | admin | `?q=` (a word of the path, the address or the account's ID), `?kind=` (`ok`, `moved`, `refused` or `failed`: 2xx, 3xx, 4xx or 5xx, or a status itself), `?per=` (requests a page, 1 to 200; without it the newest 200), `?page=` (1 the newest) | the requests log: `{"chart": [{"at", "ok", "bad"}], "most", "day": {"ok", "bad"}, "requests": [{"at", "method", "path", "status", "ms", "address", "who"}], "found", "kept", "bytes", "page", "newer", "older", "last_page", "past"}` (`newer` and `older`: whether there are pages either side, with `per`; `last_page` the last there is and `past` whether `page` is beyond it). `chart` is the last day in 48 half hours (`at` each one's start; `ok` answered or sent on, `bad` refused or failed), `requests` the newest 200 the filter leaves of the newest `kept` (5000) the log's files hold, newest first, `found` how many of those it leaves, `bytes` what the log's files take. `who` is the ID signed in on the site (null for the API's tokens and visitors); a one-use sign-in link's path is kept without its token | `400 bad_request` (a kind, a `per` or a `page` that cannot be read) | Admin, logs, requests |
| `GET /api/v1/log/requests.csv` | admin | `?q=`, `?kind=`, as `GET /api/v1/log/requests` | every request the log's files keep that the filter leaves, oldest first, as CSV (UTF-8 with its mark, times in ISO 8601 with the server's offset): `at`, `method`, `path`, `status`, `ms`, `address`, `who` | `400 bad_request` | Admin, logs, requests, CSV |
| `GET /api/v1/log/plays.csv` | admin | `?player=`, `?days=`, `?q=`, as `GET /api/v1/log/plays` (every page) | every play the filter leaves, all of its pages, as CSV (UTF-8 with its mark, times in ISO 8601 with the server's offset): `when`, `dj`, `mode`, `song`, `title`, `pattern`, `score`, `rank`, `max_combo`, `trophy` | `400 bad_request` | Admin, logs, plays, CSV |

### The admin's backups

| Call | Who | Takes | Answers | Errors | The page |
|---|---|---|---|---|---|
| `GET /api/v1/backups` | admin | | `{"backups": [{"name", "kind", "at", "size"}], "keep"}`, newest first; `kind` is `daily`, `manual` (backed up now), `restore` (before a restore), `reset` (before plays were reset) or `upload`, and `keep` how many of each kind stay | | Admin, backups |
| `POST /api/v1/backups` | admin | | backs the database up now: `201` with `{"made": name}` | | Admin, back up now |
| `POST /api/v1/backups/upload` | admin | the database file itself as the body (`Content-Type: application/octet-stream`), up to 256 MB | `201` with `{"uploaded": name}`: the file is checked (an SQLite file whose integrity check passes, with this project's tables at a version this server opens) and kept as a backup of the kind `upload`, to restore as any other | `400 refused` (not an SQLite file, damaged, not an openDMT3 database, from a newer openDMT3, an empty body), `413 too_large` (past 256 MB) | Admin, backups, upload |
| `GET /api/v1/backups/{name}` | admin | | the backup's SQLite file | `404 unknown_backup` | Admin, download |
| `DELETE /api/v1/backups/{name}` | admin | | `{"deleted": name}` | `404 unknown_backup` | Admin, delete |
| `POST /api/v1/backups/{name}/restore` | admin | `?wait=0` | puts the database back to it, backing the current one up first: `{"restored", "kept_as"}`. The restore runs as a job: the call waits for its end, or with `?wait=0` answers `202` with `{"job"}`, the job's id, at once, to follow at `GET /api/v1/jobs/{id}` | `400 refused` (a backup from a newer openDMT3), `404 unknown_backup`, `503 interrupted` (the database server ended the restore before it was kept: nothing was changed, the same call again works) | Admin, restore |

A backup kept elsewhere goes back on the server as an upload, then a restore:

```sh
NAME=$(curl -s -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/octet-stream' \
  --data-binary @opendmt3-backup-20261101-040000-daily.sqlite http://SERVER:4730/api/v1/backups/upload \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["uploaded"])')
curl -s -X POST -H "Authorization: Bearer $TOKEN" http://SERVER:4730/api/v1/backups/$NAME/restore
```

Pages and calls about other players name them by their account number (`player`), never by their login ID,
which is half of what signs them in. The cabinets' addresses and the login IDs on them are for admins only. The
owner's first account, made on the server PC's own page while the server has none, has its twin on the command line:
`--add-player ID --admin` ([server.md](server.md)).

### Shapes

A ranking (`mode` is 0 to 255, 0 is STAR; without it, the first mode played; the modes played are in `modes`).
Equal totals share a place:

```json
{"mode": 0, "name": "STAR", "modes": [0], "by": "total",
 "rows": [{"place": 1, "player": 2, "dj_name": "DJ NOVA", "total": 1400, "charts": 2}]}
```

By `month`, the same with this month's rows, and the months before it (here on a server whose clock is UTC):

```json
{"mode": 0, "name": "STAR", "modes": [0], "by": "month", "start": 1793491200,
 "rows": [{"place": 1, "player": 2, "dj_name": "DJ NOVA", "total": 900, "charts": 1}],
 "past": [{"start": 1790812800, "rows": [{"place": 1, "player": 3, "dj_name": "RIO", "total": 1300, "charts": 1}]}]}
```

A play, as `GET /api/v1/plays` lists it:

```json
{"song": 1, "title": "...", "pattern": 1, "score": 1300, "mode": 0, "mode_name": "STAR", "dj": "RIO", "player": 3,
 "level": 7, "at": 1762560600, "before": 1200, "new": true, "gain": 100,
 "rank": "A+", "combo": 214, "trophy": "silver", "accuracy": 96,
 "judged": {"max": 402, "cool": 31, "good": 4, "miss": 2, "break": 1}, "stages": []}
```

The last six are what the game's result screen shows beside the score, here and wherever a play or a best is listed
(the boards' rows, a player's `bests` and `recent`; the plays log has the first three):

- `rank`: `S++`, `S+`, `S`, `A++`, `A+`, `A`, `B`, `C` or `F`, by the game's own table: STAR's from the notes'
  judgements, the other modes' from the score. Null for a play whose result does not say it.
- `combo`: the max combo. `trophy`: `perfect_play`, `all_combo`, `gold`, `silver`, `bronze` or null.
- `judged`: how many notes were judged what, and `accuracy`, how well in whole per cent. Null for a CLUB set, whose
  result does not say.
- `stages`: a CLUB set's stages in the order they were played, `[{"song", "title", "pattern", "score"}]`; empty for any
  other play.

A CLUB set is one play: its `mode` is 2, its `song` 100000 and the set's number, its `title` the set's, its `pattern` 0
and its `score` the whole set's.

A song. A chart is one pattern of the song in one mode; each board has every player's best on it, with when it
was set (seconds since 1970). Songs come from the server's song list (imported on the Song list tab, or with
`--catalog`);
a song that was played but is not in the list has `#` and its number as its title (`#2`). A CLUB set's answer has the
same shape with one board, `set` (its number in the game) and `stages` (how many it has); both are null for a song:

```json
{"number": 1, "title": "...", "genre": "...", "composer": "...", "set": null, "stages": null,
 "charts": [{"mode": 0, "mode_name": "STAR", "pattern": 1,
             "rows": [{"place": 1, "player": 3, "dj_name": "RIO", "score": 1300, "at": 1762560600, "rank": "A+", ...}]}]}
```

A player's records:

```json
{"player": 3, "dj_name": "RIO", "summary": {"plays": 1, "songs": 1, "charts": 1, "last": 1762560600},
 "bests": [{"song": 1, "title": "...", "mode": 0, "mode_name": "STAR", "pattern": 1, "score": 1300, "at": 1762560600,
            "rank": "A+", ...}],
 "recent": [{"song": 1, "title": "...", "pattern": 1, "score": 1300, "mode": 0, "mode_name": "STAR", "dj": "RIO",
             "player": 3, "at": 1762560600, "rank": "A+", ...}],
 "places": [{"mode": 0, "mode_name": "STAR", "place": 1, "of": 2}]}
```

A DJ card, as `dj_card` in the account and a player's records:

```json
{"icon": 6, "plate": 32768, "pattern": 7, "comment": "HELLO", "skin": 3, "exp": 1000, "level": 10, "level_start": 811,
 "next_level": 1001, "pictures": true, "max_points": 4200}
```

`exp` is the experience the game is sent: that of the stages the player cleared, each by its pattern and rank in the
game's own table, with an admin's change of the level on top. `level` is the level the game shows for it (null before the server read its owner's game files).
`level_start` is the experience that level starts at and `next_level` the experience the next one starts at (null at
the last level; both null without a level): the pages' gauge of the way to the next level is
`(exp - level_start) / (next_level - level_start)`, full at the last level.
`pictures` is whether the server has the pictures to show the card. `max_points` is what the song select shows beside
the name: the balance, or 999999 while it is unlimited.

A player, as `GET /api/v1/players/{login_id}` and each change to them answer (`history`: the newest changes made to
the account, by anyone, newest first; `card_end`: the card number's last four digits; `card_since`: when that card was
dealt, null when the account was made; `old_cards`: the cards they moved off, newest first, each by its end with when
it was theirs, why it went, by whom, and a cabinet's tries of it since; `crew`: the crew they are in, with their role,
null outside one):

```json
{"login_id": "NOVA", "dj_name": "DJ NOVA", "player": 2, "is_admin": false, "disabled": false, "banned": false,
 "ban_reason": null, "created_at": 1762560000, "last_login": 1762560600, "card_end": "0417", "card_since": 1762560300,
 "old_cards": [{"card_end": "8812", "since": null, "retired_at": 1762560300, "why": "moved", "who": "NOVA",
                "tried": 2, "tried_at": 1762560500, "tried_from": "198.51.100.7"}],
 "dj_card": {"icon": 6, "plate": 32768, "pattern": 7, "comment": "HELLO", "skin": 0, "exp": 1013, "level": 11,
             "pictures": true, "max_points": 4200},
 "exp_plays": 13, "exp_extra": 1000, "max_points": 4200, "unlimited_points": false, "points_shown": 4200,
 "levels": 99, "picture": 1, "summary": {"plays": 1, "songs": 1, "charts": 1, "last": 1762560600},
 "recent": [{"song": 1, "title": "...", "pattern": 1, "score": 1300, "mode": 0, "mode_name": "STAR", "dj": "DJ NOVA",
             "player": 2, "level": 7, "at": 1762560600}],
 "history": [{"at": 1762560700, "who": "BOSS", "what": "set the level of NOVA to 11"}],
 "crew": {"crew": 3, "name": "MADE UP", "emblem": {"plate": 4, "pattern": 17, "pictures": true}, "role": "member"},
 "home_provider": null, "admin_from": null, "blocked_by": null, "held": false}
```

`home_provider`, `admin_from` and `blocked_by` are sign-in providers' keys (null: none): the one whose standing the
account lives by, the one whose admin groups give its admin right, the one blocking it now (a provider's block is a
disable with its name on it, which lifts by itself once the provider has the person again; an admin's ban is never
lifted by a provider). `held`: a provider's first sign-in made the account, which waits for an admin to let it in.


A crew, as `GET /api/v1/crews/{crew}` and each change to it answer (`emblem`: the plate and the pattern drawn over
it that the game would show, and whether the server has their pictures; `places`: its place in the crews' rankings in
all and this week, null outside one; `members`: by their points for this crew, each with their icon and level; `you`:
the caller's `role` in it, null outside it, and a waiting `invite` to it; `full`: whether it holds no more members, a
banned one keeping their place). Its leader and an admin also get `invites`, the ones it sent, newest first (each DJ's
`player`, `dj_name` and card `icon`, `by_name` who asked, `at` and `until` when it ends). `race` is the crew in CREW RACE:
`course`, what others race it by (its best member's three stages of POP in one session; null before any), and its races, as
a page of `GET /api/v1/crews/{crew}/races` has them. An admin's token gets every member
(`disabled` and `login_id` too), `history` (its change log lines, newest first) and `ledger` (the first page of `GET
/api/v1/crews/{crew}/points`, its newest 10 rows):

```json
{"crew": 3, "name": "MADE UP", "emblem": {"plate": 4, "pattern": 17, "pictures": true}, "created_at": 1762560000,
 "members_most": 30, "members_count": 2, "full": false, "leader": {"player": 2, "dj_name": "DJ NOVA"},
 "points": {"total": 1440, "week": 96}, "places": {"total": {"place": 2, "of": 9}, "week": {"place": 1, "of": 4}},
 "members": [{"place": 1, "player": 2, "dj_name": "DJ NOVA", "role": "leader", "joined_at": 1762560000,
              "points": 1200, "icon": 6, "level": 12},
             {"place": 2, "player": 3, "dj_name": "RIO", "role": "member", "joined_at": 1762560300, "points": 240,
              "icon": 1, "level": null}],
 "race": {"course": {"player": 2, "dj_name": "DJ NOVA", "score": 812000, "at": 1762560600, "stages": [
            {"song": 1, "title": "...", "pattern": 2, "level": 5, "effects": [], "score": 271000}, "..."]},
          "won": 3, "lost": 1, "recent": [
            {"at": 1762560900, "player": 3, "dj_name": "RIO", "listed": true, "kind": "crew", "won": true,
             "score": 790000, "opponent_score": 771000, "opponent": {"name": "OTHER", "crew": 4, "player": null}}]},
 "week_start": 1762128000, "you": {"role": "member", "invite": null}}
```

In a race, `listed` is false for a disabled account's (it has no page), and `opponent.crew` null for a crew that is gone or
one of the game's own.

Crew points come from the members' sessions: the server counts a session that kept a stage by the game's own table
of the mode's bonus (`source` `server`), or keeps the game's own count when the game sends one (`game`); an admin's
change is `admin`. A member's points stay with the crew when they leave; resetting a player's plays takes the points
those plays earned.

A set of missions as `GET /api/v1/missions` lists it. `source` is who made it: `starter` (the server, for good), `week` (the
server, for this week) or `admin`. `open`: whether the caller's level is enough for it. A mission's `needs` are one or more
of `score` (the three stages together), `combo`, `max_least`, `cool_most`, `good_most`, `miss_most`, `break_most`, each a
number from 1, and `all_combo` and `perfect`, true; a stage's `effects` at most one of each kind (`random`, `max_random`; `fade_out`, `fade_out_2`,
`fade_in`, `fade_in_2`; `blink`, `blink_2`, `blind`; `right`, `outward`, `left`). `mine` is the caller's best clear (null
before one), with how often they cleared it (`times`); `cleared` how many players did. A crew mission also has `people`, how
many of a crew it asks for, `members`, who of the caller's crew cleared it, and `done`:

```json
{"key": "warm_up", "kind": "challenge", "source": "starter", "title": "WARM UP", "words": "...", "level": 1,
 "starts": null, "ends": null, "open": true, "done": 1, "missions": [
  {"number": 1, "title": "First touch", "needs": {"score": 450000}, "cleared": 12, "people": null,
   "stages": [{"song": 1, "title": "...", "pattern": 1, "level": 2, "effects": ["blink"]}, "..."],
   "first": {"max_points": 300, "crew_points": 10}, "again": {"max_points": 60, "crew_points": 2},
   "mine": {"score": 738578, "combo": 512, "rank": "B", "trophy": "silver", "accuracy": 93, "at": 1762560600,
            "times": 2}}]}
```

An admin's set has no `open`, `done` and `mine`, but `shown` (whether it is not hidden), `playing` (whether it is in the game
now: shown, within its days, its songs in the song list), `picture`, `made_by` and `made_at` (null for the server's own), and
each mission `id`, what the calls about it name it by, `playable` (whether POP has its charts) and `playing` (the game lists
five crew missions at once: an admin's first, then the week's). A mission read there can be
sent back whole, changed or not.

Disabled accounts are in no ranking, board or list of everyone's plays, and have no DJ page.

The song list's state, as `song_list` in `GET /api/v1/server` (here a server whose DJ cards were not there the last
time it read the client data):

```json
{"songs": {"count": 177, "sets": 39, "at": 1762560600}, "jackets": {"count": 176, "at": 1762560600},
 "cards": {"count": {"icon": 0, "plate": 0, "pattern": 0}, "at": null},
 "missing": [{"part": "cards", "why": "The game's files have no DJ cards.", "key": "error.card.tables"}],
 "read_at": 1762560600, "older": false, "source": {"from": "folder", "path": "/games/technika", "made": null},
 "read_again": true, "folder": "/games/technika", "command": "./dmt3 catalog"}
```

With the crews' emblems read too, `cards.count` also has `crew_plate` and `crew_pattern`. `older` is true while the list
is one an older openDMT3 read, without the CLUB sets or the experience of each rank: importing it again brings them.

A song list saved by the launcher goes to a server through the same call, as its body:

```sh
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/zip' \
  --data-binary @opendmt3-song-list.zip http://SERVER:4730/api/v1/server/song_list
```

## Errors

Every error under `/api/`, a wrong path or method included, answers its HTTP status and
`{"error": {"code": "...", "message": "..."}}`: `bad_request` (400, such as a mode outside 0 to 255),
`refused` (400, a change the rules refuse, with the reason), `wrong_sign_in` (401), `sign_in` (401, no token, or
one that no longer works), `admin_only`, `read_only` (a read-only named token), `wrong_password` (403, the current
password on a change), `not_leader` (403, a crew's change by a member who does not lead it) and `banned` (403, a
banned account's sign-in, with its `reason`), `unknown_song`, `unknown_player`, `unknown_crew`, `unknown_invite`,
`unknown_member`, `unknown_backup`, `unknown_cabinet`, `unknown_token`,
`no_installer`, `no_game_folder` and `not_found` (404), `method_not_allowed` (405, with `Allow`, the methods the path
takes), `busy` and `not_read` (409, the song list imported while another import goes, or a song list that cannot be
read),
`too_large` (413, an upload past its limit, or a JSON body past 64 KB), `too_many_tries` (429, with `Retry-After`,
the seconds to wait) and `server_error` (500, the server failed; the reason is in its log). Every
answer under `/api/`, an error or a file too, carries `Cache-Control: no-store`.

Any call may also answer `too_many_requests` (429, with `Retry-After`) when its caller asked for more than its share of
the server's work: a token (or a sign-in) has 1 call answered at once and 30 seconds of the server's processor time a
minute, an address 8 and 90, and up to 32 more calls of each wait their turn, a call that waited being refused when the
seconds were spent meanwhile ([server.md](server.md#many-players-at-once)). A program that waits as `Retry-After` says
never loses a call.
