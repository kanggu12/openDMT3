# Testing

The tests need no game files: they make stand-ins of their own (client data with small stand-ins for the game's files,
a client with the bytes the display fix looks for). Only the Wine tests, and a few unit tests when `OPENDMT3_GAME_DIR`
is set (`unit*` in [Test cases](test-cases.md)), use real client data: your own, which never goes in the repository.
Nothing a test runs opens a window on your screen: the window tests run on a virtual screen in a container, and the
launcher refuses to open its window or the game under the unit tests.

[Test cases](test-cases.md) lists every case with what checks it.

## Where the tests are

| Folder | Holds |
|---|---|
| `tests/core/` | The unit tests of `opendmt3/core`: the client data, its formats, the setup steps, the settings values, the error words |
| `tests/server/` | The unit tests of `opendmt3/server`: the game protocol, the services, the database, the site and the API |
| `tests/client/` | The unit tests of `opendmt3/client`: the launcher's jobs, its theme and pictures, its link to a server |
| `tests/` | `test_architecture.py` (the parts' boundary), `test_front_door.py` and `test_setup_wizard.py` (`./dmt3` and its wizard), `test_docs.py` (the guides, CONTRIBUTING.md, CHANGELOG.md and `.github/`), `test_words.py` (the words people read), `test_release_notes.py` (a release's version and notes, the workflows' pins), `test_launcher_licences.py` and `test_windows_build.py` (the Windows build), `test_parallel_runner.py` (the runner below) |
| `tests/e2e/` | The end-to-end suites: `windows/`, `ui/`, `web/`, `load/`, `upgrade/` |
| `native/cardreader/` | `test_native.c`: the in-game layer's settings, frame clock, keys, menu and question, layout and pictures, run by `test.sh` |

`./dmt3 test` runs the unit tests, the boundary test on its own and pyflakes over the package, the tests, `dmt3` and
the scripts that build and release openDMT3 (`packaging/`, `.github/`), all on the Python that runs it or the one
`--python PATH` names (a Python with the site's libraries and pyflakes). [CI](#ci) runs the same on Python 3.10 and
3.12, and the suites below that need no game files.

The unit tests run on several processes at once (`tests/parallel.py`, as many as the cores, at most eight):

- **How they are shared out.** Each process takes the next test class as it finishes one, the longest of the last run
  first, and a class long beside the whole run is cut into pieces of its tests; the results are added up and said as
  one run says them.
- **How long.** The unit tests, run by turns in one process and on eight, on a 32-core PC under a load of 3 to 7: 124
  and 157 s in one process, 37 and 47 s on eight.
- **One process.** `--one-process` runs them one after another, as `python -m unittest discover -s tests -t .` does;
  `--jobs N` sets the number of processes.
- **No test counts on another.** `python -m tests.parallel --shuffle SEED` hands the classes out in another order
  (four seeds on 2, 3, 8 and 16 processes gave the plain run's results).
- **The timed tests run alone.** The nine tests that time what the PC does while they run (how soon a server answers
  beside a misbehaving caller or a held database, an event loop's longest stall, the first places' walk against the
  history's length) run after the rest on a process of their own (`ALONE` in `tests/parallel.py`, each with why).
- **A failure.** A failing piece shows what its tests printed while it ran and how many pieces ran before it on its
  process (each process's order in `build/test-order.json`, to run them again in one process); a process that crashes
  is said as an error of what it ran, with the end of what it printed and Python's report of where it was.
- **The launcher's folder.** Every test process gives the launcher's own folder a temporary one
  (`tests/__init__.py`).

## What runs where

| Suite | Covers | Command | Time |
|---|---|---|---|
| Unit | The game's formats, the setup, the settings values, the game server (framing, cipher, login, results, fuzzing, its first places in memory), accounts, the database and its upgrades, backups, the site and the API (its work off the event loop, its kept lists, its fair shares), cabinets, visitors and threads at once, the launcher's jobs, the theme's contrast and pictures, the error words, the parts' boundary, the front door's commands | `./dmt3 test`, or `python -m tests.parallel` | 45 s on eight processes (2 to 3 min in one) |
| Launcher screens | The first-start guide, every page, the dialogs (keys, clicks, a resize), the start-up error window, the installer's states, the keyboard focus; at 960x640, 1180x760 and 1600x1000, in English and Korean | `tests/e2e/ui/run.sh OUT_DIR` | 6 min |
| Site screens | Every page signed in, at a desktop and a phone width, in English and Korean, the crews' pages as their leader, a member, an invited player and a visitor see them, the questions asked first, a token shown once, the upload fields by mouse, keyboard and screen reader, both uploads, maintenance off and on | `tests/e2e/web/run.sh OUT_DIR` | 6 min |
| Native | The in-game layer's own parts, built with MinGW and run under Wine, both in containers | `native/cardreader/test.sh` | 1 min |
| Wine | The real client and the built installer on a virtual screen: installer to a card login, the in-game buttons, question, pointer, frame pacing and sound device, a whole song on the real client (the stage failed with no input, so no result is sent), offline as a guest, two real cabinets on one server at once, the link's keep-alive, the link after the server restarts, an installer over an older open launcher, an update (an unsigned one refused), two machines through the site, removing openDMT3, repairing it | `tests/e2e/windows/*.sh` | 5 to 20 min |
| Wine on the GPU | The Wine tests drawn on the PC's own graphics card through WSL 2 instead of Mesa's software renderer: the renderer proved with a known picture, `install_and_play.sh`, `play_a_song.sh` and `ingame.sh` on it, and the game's and openDMT3's frame costs measured on the GPU and the CPU, the picture's GPU time by pass, two builds' pictures of the same frames held against each other, and the game with the layer at the screen sizes players have ([below](#wine-on-the-gpu)) | `tests/e2e/windows/gpu/check.sh OUT_DIR`, `OPENDMT3_WINE_GPU=1 tests/e2e/windows/ingame.sh ...`, `tests/e2e/windows/gpu/measure.sh ...`, `tests/e2e/windows/gpu/pictures.py A_DIR B_DIR`, `OPENDMT3_WINE_GPU=1 tests/e2e/windows/gpu/sizes.sh ...` | 2 min; as on the CPU; 35 min a screen size; 70 min |
| Windows scaling | The launcher's screens with Windows' own Python and Tk under Wine at 100 %, 125 %, 150 % and 200 % (1920x1080 and 3840x2160), in English and Korean, measured as the Linux run measures them, every guide step and page again at the window's smallest size; the made-up archives made and read with the official 7-Zip for Windows (`packaging/windows/sevenzip.sh`, its downloads kept in `OUT_DIR/cache`) | `tests/e2e/ui/run_wine.sh OUT_DIR` | 30 min |
| Load | One server process on a made-up history of 300,000 plays for 30 minutes, with 120 crews of 60 % of its players, their crew points, 20,000 crew races and 40,000 cleared missions: 63 stand-in cabinets (their players in crews, earning them points; STAR's stages, a crew race and a mission in turn) and a bad one (garbage, a login it never reads, a message cut half way), 20 visitors on the site (the rankings by total, this week, level, song and crews, CREW, its missions and the busiest crew's page among the pages) and a program asking for every play as a file over and over; halfway, a crew of a cabinet's player disbanded. Every good cabinet online all the time, 95 % of the keep-alives within 250 ms and every one within 2 s, half the logins within 500 ms, every session kept, each page within 1 s for 95 % of the visitors' asks and none refused, every call of the program answered (one at a time), the disband answered, memory steady after the first third | `python tests/e2e/load/cabinets.py` | 31 min |
| Server package on Windows | The Windows server package (`packaging/windows/server.sh`) under Wine with no network: setup, a song list, start in the background, `/health`, the site and the API, the installer it brings handed out, status, invite, the firewall's commands, the launcher of a release signing in to it, stop, a run in the foreground stopped from another process, its banner, repair, removal | `tests/e2e/windows/server_package.sh ZIP OUT_DIR [LAUNCHER_PACKAGE]` | 5 min |
| HTTPS | `./dmt3 expose` on a copy of the tree with ports of its own (`./dmt3 ports`): Caddy's local authority (the root verifies the certificate, HTTP sent to HTTPS, an admin signs in, the site's own port closed), Pebble as an ACME authority, `--off`, the moved game port told to launchers, the banner in the log | `tests/e2e/expose/run.sh OUT_DIR [IMAGE]` | 2 min |
| Server packages for Linux and macOS | The four packages (`packaging/server/bundle.sh`) put together from their pinned files in a container with no network, the same bytes from the same tree; CI's package job unpacks and runs each on its own system and processor (Linux x64 and arm64 in a bare Debian 10, macOS on Intel and Apple silicon): `--version`, setup, start, `/health` and the admin pages', a made-up archive listed with the package's 7-Zip, repair, stop, and the one-line install from a folder of the files | `packaging/server/bundle.sh OUT_DIR [TARGET ...]` | 2 min |
| One-line install | `packaging/server/install.sh` as a user of its own, with this tree's package for Linux x64: in a bare Debian 10 with no Python and no network, a first install from a script (no account made and its command said, the server started, its addresses said), setup, start finding it running, `/health`, the install again while it runs, a later release whose package is not the release's and one whose package does not start (each refused, the server running on), `--uninstall` keeping the data, a first install at a terminal `script` gives it (the owner's account asked for there and made, the server started with it); then over an install the last release's line made with Python (taken over, the data kept), `expose` with Caddy beside it, `--uninstall` | `tests/e2e/install/run.sh OUT_DIR` | 3 min |
| Helm | The chart on a kind cluster: ready, `/health`, the sign-in page, the game's port, the Secret's account signing in through the API, a restart, `helm test` | `deploy/kind/up.sh [--down]` | 4 min |
| Images | The server's image for amd64 and arm64 with buildx (arm64 under QEMU: `docker run --privileged --rm tonistiigi/binfmt --install arm64` once), each started and answering `/health` | `docker buildx build --platform linux/arm64 -f packaging/docker/Dockerfile --load .` | 3 min |
| Database servers | The database layer on PostgreSQL, MySQL and MariaDB, each in a container of its own: a database made with SQLite's tables and compared with them, many opening it at once, a newer one or one with tables of its own refused, a later step in each server's words and a MySQL upgrade cut short going on, values and literals as written, answers as SQLite's, one writer at a time, a held lock, a deadlock and a lost connection each told and tried again, a write never done twice, the sessions' rules, TLS off, prefer and on, the pool's bound; with the layer's, the settings' and SQLite's upgrade tests | `tests/e2e/db/run.sh` (`OPENDMT3_DB_IMAGES=oldest` for the oldest release openDMT3 takes: PostgreSQL 13, MySQL 8.0.23, MariaDB 10.6; `latest` for the newest of each) | 3 min |
| First start on database servers | Each release of PostgreSQL (12 to 19), MySQL (5.7 to 9.7) and MariaDB (10.5 to 12.3) from a clean server in a container of its own, and in each the server's own first start: an empty database, one holding another program's tables (kept as they were), one not there that the account may make (made in UTF-8) or may not (refused in one line with the command, the command run as the server's admin, then the start again, running), an odd name, an account refused the database or the right to make tables, latin1 defaults and another collation, the server in UTC+9 (Korean, 4-byte characters and a moment back as they went in), a start killed halfway and started twice more, and a first start killed after each statement in turn, then made again (the tables as one made in one go and as SQLite's); a release older than the oldest taken refused in one line. Never a traceback | `tests/e2e/db/init.sh OUT_DIR [IMAGE ...]` (`OPENDMT3_INIT_SWEEP=full`: a kill after every statement, not a sample) | 3 min a release; 10 min with `full` |
| Upgrade | A database the last release's server made (accounts and plays), opened by this tree's server: upgraded with its owner's-only copy kept first, nothing lost, the same players sign in, and what the newer server adds works on it (a crew made, a player moved to a new card, through the API) | `tests/e2e/upgrade/run.sh vX.Y.Z OUT_DIR` | 2 min |
| Sign-in providers | The OpenID Connect and LDAP clients (`server/services/oidc.py`, `directory.py`) against a real Keycloak, OpenLDAP and Samba as an Active Directory domain controller, each in its own container with made-up people, passwords and certificates: Keycloak's own sign-in page, its tokens, a token for another client, a key rolled in, the offline refresh while the person is disabled and taken out of a group, back-channel logout; LDAPS and StartTLS, a wrong name, an unknown authority and an expired certificate refused, no TLS refused by the directory; every sign-in name of Active Directory, nested groups, its reasons (disabled, expired, a new password asked), the standing check while an admin changes people; then 200 sign-ins at once on Samba and 30 through Keycloak's page, and Samba paused while sign-ins come and let go again | `tests/e2e/auth/run.sh OUT_DIR` | 4 min |
| The services apart | The game, site and admin services started at the same moment on an empty PostgreSQL (13, 17, 19) and MariaDB (10.6, 11.8, 12.3), each without and with a Valkey beside them: every service ready, the database made once, the three rows of presence, and with the cache every service saying it answers | `tests/e2e/split/race.sh OUT [ROUNDS] [BACKEND]` (`OPENDMT3_DB_IMAGES=oldest\|newest\|latest`, `OPENDMT3_CACHE_IMAGE=valkey/valkey:8.1.12`) | 1 min a backend's two rounds |
| The services apart under faults | The three services on a PostgreSQL with a Valkey reached through a proxy that can slow it, under cabinets, a signed-in visitor and the admin site: the cache stopped, slowed past the server's wait and within it, restarted; each service stopped and started again. Each part judged a fault at a time: the cabinets, the pages, each service's word on the cache, the rows of presence, docker stop's seconds, no result lost but those sent while the game stopped | `tests/e2e/split/faults.sh OUT` | 12 min |
| `./dmt3 layout` | A server set up, its services taken apart on a PostgreSQL beside it, its data's commands after `./dmt3 down`, one process again, apart again, removed with its data; another on a MariaDB, stopped by Ctrl-C and by its terminal's closing at each step, then apart | `tests/e2e/layout/run.sh [IMAGE]` | 7 min |
| The cache | Each release openDMT3 takes and one it refuses (Redis 6.0 to 8, Valkey 7.2 to 8.1), signed in four ways (none, a password, a narrow ACL user, TLS checked against an internal authority): the sheet's checks, the server's calls, two services sharing a list, then the cache stopped (every call answered at once, away) and started again | `tests/e2e/cache/run.sh OUT [IMAGE ...]` (`PYTHON`: one with the server's libraries and redis-py) | 3 min |

The site's tests and the server need `starlette`, `jinja2`, `uvicorn`, `python-multipart` and `pillow` (the versions
in [server.md](server.md#with-python)), and the site's tests `httpx` as well; without them those tests are skipped and
say so. The launcher's window tests need Tk: on a Python without it (a server's) they are skipped too. The archives'
tests need 7-Zip (`OPENDMT3_7ZIP` naming it, or `7zz`, `7z` or `7za` on the PATH; CI's is the official one) and are
skipped without it. The sign-in providers' tests need `ldap3` and `PyJWT` (2.4.0 or newer) with `cryptography`, and are
skipped without them; their classes against real servers (`KeycloakTest`, `OpenLdapTest`, `SambaAdTest`) run only
inside `tests/e2e/auth/run.sh`, which gives them the servers' addresses. The rest pass on Python 3.10, the oldest a
server runs on.

## The layout checks

The launcher's check (`tests/e2e/ui/shots.py`) walks every widget of each screen and fails on text cut off, a wrapping
label never told its width, a button squeezed, anything past the window's right edge, anything hidden past the window's
bottom edge with no way to scroll to it, or a menu column whose names run under its foot (the status, **Save a report**
and **PLAY**, or the guide's buttons); **Play** must show whole at the size the launcher opens at, and a page's scroll
bar must leave the page its whole width. Its spacing pass (`tests/e2e/ui/spacing.py`, as OpenDMTQ's) fails on two
boxes that touch or overlap, words over a box they are no part of, words closer to the edge of the menu column or a
card than its padding, words lying on a page's field outside any card, gaps between stacked boxes off the
launcher's spacing scale, two edges that run beside each other less than 10 logical pixels apart and not on each other (a
card's, a field's, a key's, a rule, the head's bright line), words on a rule, and what starts or ends a few pixels off its
card's padding (tried first on a page made up to fail each of these); every drop-down on every page is opened and its list must lie whole on the screen and over
everything at its corners (read from the screen's own pixels); and no screen may light two main actions at once. Its
composition pass (`tests/e2e/ui/compose.py`) holds every page, guide step and dialog to one size for each role of key
(height, room either side of the words, least width; none stretched across its card), the words of every key in its
middle by their ink (their capitals', or their Hangul syllables'), every word in the type's steps and no card's or
dialog's name smaller than the body under it, a setting's name and control on one line and one group's controls at
one edge, sliders long enough to set a value by, one left edge for the head's line and the cards, no card for one
control and a line, no list of three cards across the column on a short page wide enough for two side by side, a
status panel's lamp saying the whole check as the foot does, no key or tag in a card's cut corner (the cut and the
card's padding), cards side by side ending on one line, and the page's own colour round every card, in the gaps and
beyond each cut corner, a result panel's second one included (read from the screen); it is tried first on pages
made up to fail each of these. The
forms are used as a person uses them: a wrong value said under its field and gone with the next key, Show in the Tab
order after its password, and the sign-in against a made-up server in each state (asked, a wrong ID or password, not
answering, too many tries, banned), each said where it belongs and scrolled into view. A run with no new screenshot
for five minutes prints its stack and ends, failing: a window that never finishes drawing would hold it silent
otherwise. `tests/e2e/ui/start.py` starts the launcher as starts are (the guide done, a player, a last game) at each
size: PLAY, PLAY with the window resized before its first drawing, every page as the first one drawn and the guide's
first step, each start in a process of its own with a minute to finish drawing its first page. The
site's check (`tests/e2e/web/shoot.js`, measuring with `measure.js`) fails on anything past a page's right edge, words
cut off inside a box that hides its overflow, a stacked row's cell with no label at the phone width or with its value
wrapping back under its label, a word broken inside itself (a column squeezed under it), a gap inside a number (a step
between its characters off the face's own advance; every page is measured for it again as the headless shell draws it,
`tests/e2e/web/shell.js`, where each glyph is stepped by a whole pixel unless the page says otherwise, while the usual
headless steps by the face's advances), a word of the phone menu that does not fit, a button whose words are out of
its middle, boxes that touch or overlap, words nearer a box's edge than its padding, a gap between two boxes off the
site's scale (steps of 2 px up to 32, then 36, 40, 48, 56, 64), words straight on the page's background, two edges
(borders, rules, fills) that run side by side and are neither one line nor 12 px apart (10 on a phone; the keys of one
group, the parts of one control, one chart and one picture left out), a box or a rule in a card that starts or ends a
few pixels off the card's padding, a lit row that stops before the card's edge, a card whose first or last line stands
nearer its top or foot than its sides' padding or much farther, words nearly touching an edge that is not theirs or a
tag, a card not drawn on all its four sides in one weight, a floating layer (the charts' tips, opened by pointing at
the first, the middle and the last of each kind) not wholly on the screen or with something over it, and a question
asked first that does not fit. Both also count what they looked at, so a page that silently stops being visited fails
the run.

What a page shows between two states is checked on its own (`tests/e2e/ui/flicker.sh OUT_DIR [LANG] [PAGES] [SCALE]`, eight
minutes): the launcher on Windows' Python under Wine presses every choice of every settings page, opens every drop-down and
every page, the guide and the other language, while another process reads the virtual screen's own memory, more than a
thousand times a second (`flicker.py`). A pixel that shows something else than before and after the change, and nothing
between the two, is one that flashed (the pressed control's own new look, there at once, is not); more than 2 in a
thousand of them for longer than a display at 60 Hz shows a picture fail the run, with the pictures before, at the worst
moment and after written out. Wine shows a window's parts one after the other, so on a machine busy with other work a page
in the middle of that can be caught: run it again on a quiet one. On a Windows machine whose screen nobody uses, its two
halves read the desktop itself (`flicker.py watch --screen desktop`): version 0.8.0 flashed at 43 of 79 changes
on such a desktop, for 28 to 295 ms.

Each check is tested itself: `OPENDMT3_REPO` points it at a copy of the tree, and `tests/e2e/web/selftest.sh OUT_DIR`
plants fifteen faults in a copy (a table that sticks out on a phone, words cut off in a box of a fixed height, a stacked
cell with no label, a button's words out of its middle, the phone menu cut, a group's name smaller than its rows, a
small key off its role's padding, the head's stage under the bar, a Korean page's table breaking a word inside itself,
the page's words stepped by whole pixels again, the cards 8 px from each other, one's own row lit short of the card's
edge, a list's first line right under its head, an ID a space's width from its name, a result's card without its foot's
edge) and passes only when the check catches each. The launcher's check for hidden content tries itself at every run, at that run's fonts and scale, on a made-up
page taller than the window: it must be said hidden where it cannot scroll (a scroll area with its region cut, a plain
box) and not where it scrolls; and its check of the menu column on names made taller than the column holds.

## The load test with crews, before and after

The load test's day on 0.4.2's tree before the crews (its own history and six pages) and after (the crews in its
history, the cabinets' players in them, thirteen pages for the visitors, a crew disbanded halfway), ten minutes each,
the server and the test sharing two processors (`taskset`) of a PC busy with other work. Both passed; the visitors'
pages are the same twenty visitors' asks spread over more pages after:

| | Before | After |
|:---|---:|---:|
| Keep-alives, 95 % within | 41.9 ms | 21.2 ms |
| The slowest keep-alive | 146 ms | 119 ms |
| Card logins, half within (95 %) | 33 ms (140) | 21 ms (99) |
| Home, 95 % within | 606 ms | 287 ms |
| Rankings by total | 554 ms | 246 ms |
| Songs, the most played song | 812 ms, 920 ms | 405 ms, 615 ms |
| The busiest DJ, a typical DJ | 564 ms, 538 ms | 405 ms, 358 ms |
| This week, Level, By song | | 274 ms, 532 ms, 447 ms |
| The crews' rankings (in all, this week) | | 194 ms, 210 ms |
| CREW, the busiest crew's page | | 311 ms, 376 ms |
| The server's memory at the end | 92 MB | 95 MB |

The crews' lists made from the database before they are kept, on the made-up histories of 300,000 and 1,000,000 plays
(120 crews of 600 members, 37,678 and 168,714 rows of crew points): the crews' ranking in all 1.6 and 6.0 ms, this
week's 0.2 and 0.4 ms, every crew for the admin's list 2.0 and 6.4 ms, the busiest crew's members by their points 0.3
and 8.3 ms, a crew's points and its ledger's newest rows under a millisecond.

## The database servers under the crowd, before and after

`tests/e2e/db/crowd.sh OUT 2`: the load test's crowd (64 cabinets, one of them bad; 20 visitors on the site; a program
asking for every play as a file over and over) on a made-up history of 300,000 plays, two minutes a backend, one
after another in the same containers (two processors each: the load with the server, and the database server beside
it), the history made in SQLite and copied to the server database by the server's own start. Before: the server
databases as first ported; after: what the measurements below found, done.

| Backend | Pages' 95th percentile, before | After | Keep-alives' 95th percentile, after | Card logins' median, after | Result after |
|:---|---:|---:|---:|---:|:---|
| SQLite | 0.20 - 0.44 s | 0.25 - 0.48 s | 10.8 ms | 23 ms | passed |
| PostgreSQL 17 | 3.4 - 7.5 s | 0.14 - 0.24 s | 21 ms | 59 ms | passed |
| MySQL 8.4 | 12.6 - 22.4 s | 0.12 - 0.21 s | 34 ms | 32 ms | passed |
| MariaDB 11.8 | 15.0 - 24.5 s | 0.12 - 0.20 s | 20 ms | 40 ms | passed |

After, on all four: every cabinet online all the time, every stage kept, every daily backup made, no traceback in any
server's log. SQLite's "before" ran at another hour of a PC busy with other work; within the "after" batch every
server database's pages are at or under SQLite's. A server database hands everyone's lists out as they are for 2 s,
then at once while they are made again behind the answer; SQLite makes them in the state each request reads.

What made them slow, measured (each page alone with every statement's time and rows, the plans of the slowest, the
interpreter's time under the crowd), and what was done:

| Found | Measured | Done |
|:---|:---|:---|
| The program's plays file read 300,000 rows in one statement on a site thread | half the interpreter on PostgreSQL, 200 MB | a span of time a statement on servers |
| A play every third of a second made every visitor's lists again | the lists 18 % of the interpreter | the lists behind the plays on servers (2 s, made again after the answer) |
| PostgreSQL's driver sent a statement a row for many rows | a page's 2,000-row table 1.2 s; the copy 255 s | many rows a statement: the copy 12.8 s |
| A fresh copy's statistics said its tables were empty | a 46 ms statement took 8.9 s on MySQL | the tables analysed after the copy |
| MySQL's recursive walks of an index | 2 s (songs) and 160 ms (modes) a page | statements of the servers' own |
| Home looked each connected cabinet's player up alone | 64 round trips a page | one statement |

The crowd also found, each fixed with its test: MySQL's and MariaDB's backup reading under READ COMMITTED (DB-15),
PostgreSQL's backup ended by its minute idle in a transaction (DB-16), and the site's pool of ten connections spent
by requests waiting for a thread (SERVICES-04).

MariaDB 10.6 (Ubuntu 22.04's own) builds an index's descending column ascending, so the plays' index by chart is read
backwards there. In one batch with SQLite and MariaDB 11.8 (`crowd.sh OUT 2 sqlite mariadb=mariadb:10.6
mariadb=mariadb:11.8`, the PC's loads 10 to 19): passed on all three, every cabinet online; the pages' 95th
percentile 0.17 - 0.38 s on 10.6, 0.10 - 0.18 s on 11.8 and 0.36 - 0.70 s on SQLite; keep-alives' 46, 33 and 17 ms.
Made cold, the rankings by total took 0.37 s on 10.6 against 0.10 s on 11.8 (another plan for the same statement);
on a server database those lists are made behind the answer, so no visitor waits for them.

`tests/e2e/db/crash.sh`: 200 results through the game server's path with its spool, the database server stopped for
22 s and the sender killed while it was away, a new sender going on: on PostgreSQL, MySQL and MariaDB every result
kept exactly once (4, 5 and 1 of them through the spool), none lost, the spool empty after.

## The services apart, their faults and a cache

`tests/e2e/split/race.sh OUT 2 BACKEND` with `OPENDMT3_DB_IMAGES` and `OPENDMT3_CACHE_IMAGE`: the game, site and
admin services started at the same moment on an empty database, two rounds a cell, the seconds from their start to
each one's readiness (the cache, when there is one, started before the database, so both kinds of cell give the
database the same head start; the cells with a cache ran later, at loads 8 to 10 against 2 to 5). Every cell passed:
the database made once at this version, the three rows of presence, no traceback, and with the cache every service
saying it answers.

| Database | Ready without a cache (game, site, admin) | With a Valkey 8.1 beside them |
|:---|:---|:---|
| PostgreSQL 13 | 2.8, 2.9, 3.1 s | 3.0, 3.2, 3.5 s |
| PostgreSQL 17 | 2.7, 2.9, 3.0 s | 3.0, 3.1, 3.3 s |
| PostgreSQL 19 | 1.9, 1.9, 2.1 s | 2.9, 3.1, 3.2 s |
| MariaDB 10.6 | 4.9, 5.0, 5.2 s | 5.0, 5.2, 5.3 s |
| MariaDB 11.8 | 4.9, 5.0, 5.2 s | 5.9, 6.0, 6.2 s |
| MariaDB 12.3 | 6.8, 6.9, 7.0 s | 6.8, 7.0, 7.2 s |

`tests/e2e/split/faults.sh OUT`: the three services on PostgreSQL 17 with a Valkey behind faults.py's proxy, eight
cabinets on the game service, a signed-in visitor on the site and the admin site asked, a fault at a time with a quiet
while after each. All 54 checks passed:

| Fault | What held |
|:---|:---|
| The cache stopped for 45 s | Every cabinet online, the site's pages answering (95 % within 18 ms), each service saying the cache away, then answering again 13 to 25 s after it was back (its pause, 5 s then 30 s, and a keeper's ask every 15 s) |
| Slowed past the server's wait (0.5 s an answer) for 45 s | The same; answering again 3 to 26 s after |
| Slowed within the wait (0.05 s) for 30 s | Never said away, the pages as before |
| Restarted (its keys gone) | Every cabinet online, the pages answering, the cache answering again within 9 s |
| The game service stopped for 20 s | `docker stop` 0.31 s, exit 0; its row of presence gone at once and back 0.7 s after its start; every cabinet linked again 0.6 s after; the site and the admin site answering throughout |
| The site service stopped | 0.50 s, exit 0; every cabinet online throughout; its pages back, the visitor's sign-in kept (one signing secret) |
| The admin service stopped | 0.59 s, exit 0; every cabinet online and the site answering throughout |
| All of it | 291 results sent by the cabinets, none lost; no traceback in any service's log |

Real runs of `./dmt3 cache` in a copy of the tree (one process and apart, a cache on that does not pass, off and on
again apart, `layout split` and `one` with it; the site's lists in the cache once a signed-in player asked its pages:
none with one process, 7 apart) and of the chart's own Valkey on kind (each service's metrics and the Server tab's cache
answering, the password in no pod's spec and kept by an upgrade, the cache restarted while the site kept answering)
passed every check. The database run (`tests/e2e/db/run.sh`) has every list the players' pages make held by the cache
and read by another process of the site on PostgreSQL, MySQL and MariaDB.

The crowd on the services apart on PostgreSQL 17 (`crowd.sh OUT 10 postgresql+split postgresql+split+cache`), one
after the other on a PC with other work (loads 3 to 5): both passed, every cabinet online, every stage kept, card
logins 6 ms at the median and 11 ms for 95 % in both. The pages' medians were the same within 5 ms; their 95th
percentiles came 5 to 27 ms later with the cache (Home 127 and 141 ms, Songs 111 and 138 ms, a typical DJ 100 and 116
ms). The cache found no list in 3,763 asks: one site process keeps the lists it makes itself, and reads the cache's
only once it starts again (those of the state it finds); no other process makes them. A cache pays where several
processes of the site read the same lists; with one process of each service it costs that little.

## Wine

`packaging/wine` is the image: Wine, a virtual screen and the tools to click and take screenshots, with no network.
The tests take the built installer from `packaging/windows/build.sh` and a copy of your own client data, mounted read
only (PLAY only reads the client data, so a game played from it proves nothing of it had to be written).

Each script's first lines give its arguments. Those that play take the copy as `GAME_PARENT`, a folder holding it up
to four levels down, when they start from the installer, or as `GAME_DIR`, the folder itself, for `net_green.sh`,
`server_restart.sh` and `two_cabinets.sh`, which make openDMT3's folder for it themselves. `RELEASES_DIR` is a
build's `OUT_DIR/releases` and `BUILD_DIR` its `OUT_DIR`; the screenshots go to `OUT_DIR`. `LINK_SOURCE` is a folder
the copy's files may be links into (mounted read only), and `WINE_DLLS` a folder of the 32-bit system DLLs the game
needs and Wine lacks (`mfc42.dll`, from a Windows PC's `SysWOW64`). `setup_over.sh`, `update.sh`, `update_delta.sh`
and `repair.sh` need no client data.

| Script | Passes when |
|---|---|
| `install_and_play.sh` | The installer, the guide clicked through, PLAY, and the DJ logged in by card on the launcher's server, still playing 15 seconds later |
| `play_a_song.sh` | As `install_and_play.sh`, then a whole song with the game's own timers: still open six minutes after the login, its link kept, no crash dump. `GAME_AT=` puts the game on the Desktop under another name (Korean letters, or folders long enough to pass 260 characters: the launcher's log then says it played through its short path); `MODIFIED=1` for a copy whose client is a modified PC client (no screen fit) |
| `offline_play.sh` | The installer, the guide with Offline, PLAY, and the game as a guest 15 seconds after TOUCH to START, with no card and no server |
| `two_cabinets.sh` | Two real clients on one server at once, each with its own copy of the client data and its own player's card: both online from their own addresses, both players logged in by card, neither link lost before the end |
| `net_green.sh` | The client's link went online once and stayed, keep-alives answered all along |
| `server_restart.sh` | The game came back online by itself after the server was stopped and started again on the same database, and stayed |
| `setup_over.sh` | The installer over an older, open launcher asked, updated it and started the new one, the desktop shortcut and playing when Windows starts kept |
| `update.sh` | An installed launcher refused an update without a signature it takes, and one that carries another `Update.exe`, with nothing of them in the install folder (`packages\` and `Update.exe` as they were); then found a newer one, fetched and checked it, updated itself, started again and knows it is the newest, the desktop shortcut and playing when Windows starts kept. The made-up update is signed with a key pair made for the run |
| `update_delta.sh` | An installed launcher updated itself from a feed with only the next version's delta package: the launcher fetched the delta and checked it by its own signature, the installed `Update.exe` put the package together from the one installed in the launcher's own folder, the launcher found it holds the files that were signed, and the next version started with its changed and added files |
| `remote_play.sh` | A second machine downloaded the launcher from a server's site, installed it, signed in, and its game logged in on that server by card |
| `repair.sh` | `--repair` put back a lost launcher file and a changed updater; with `openDMT3.exe` lost, the console program named the installer's Repair; the installer over the same version offered Repair, which put the file back, kept the settings and started the launcher |
| `ingame.sh` | Every step of [the in-game layer's test](#what-ingamesh-checks), over four plays of the real client: the layer's parts on this PC, then offline with the picture defaults, with FSR 1 at 80 and SMAA High, and with NVIDIA NIS and SMAA Ultra |
| `render.sh` | [The game drawn at the screen's size](architecture.md#the-game-drawn-at-the-screens-size) and [supersampled](architecture.md#supersampling), without the game (four minutes): a 32-bit Direct3D 9 program (`ingame/render_probe.c`) loads the built `CRT_R1.dll` as the game does and asks for a 1280x768 back buffer in a window over a 1920x1080 screen with `OPENDMT3_RENDER=display`. It is answered 1280x768 everywhere the game reads a size (its back buffer, a render-target texture's level and surface, the viewport, a viewport of its own set and read back, a screenshot of its own read into a 1280x768 surface), and the frame it drew, dumped by the chain at 1800x1080, has each of its parts where the game's would land (`ingame/render_probe.py`: through its projection, through a copy into its texture and back, and in screen-space vertices as the game's videos are drawn), and a texture drawn larger keeps its far side out of its edge; all of it again after a device reset, then with `ssaa-2x` and `ssaa-4x` and stepped down while it runs; and the picture's tone over every upscale filter, each pixel held to the tone's sums over the frame without it (`ingame/tone_probe.py`); and the bars with the picture blurred in them, held to a blur worked out on the same frame and to the same bars some frames later (`ingame/bars_probe.py`); and a picture of the game's own [twice as large](architecture.md#the-games-pictures-twice-as-large), its colours and alpha held to the network's, worked out again from its weights, also when it is filled again and after a reset, with a page of letters written into while it is drawn with (`ingame/textures_probe.py`), and pictures loaded and let go of by one thread for 8 s while the other draws with them. It reads only `D3DX9_40.dll` from the client data, for the chain's shaders |
| `videos.sh` | [The background videos decoded ahead](architecture.md#the-background-videos), without the game (two minutes): videos read out of the client data, each played twice with the game's own Bink, as the client decodes it and by `video.c`, every plane of every picture compared to the byte (`ingame/videos_probe.c`). Not in CI, which has no client data |
| `touch.sh` | [The touch screen](architecture.md#the-touch-screen), without the game (a minute): a 32-bit program (`ingame/touch_probe.c`) loads the built `CRT_R1.dll` and `multiDLL.dll` as the game's imports do and calls the stand-in as the game does, with touches made up by `OPENDMT3_TOUCH_INJECT` (Wine has no touch screen to make them with), each read read back the way the game reads it. The stand-in has the three names the client imports at the original's numbers and no other; beside openDMT3's library it opens, and a finger is a press at its place, a second one while it holds a new finger, the second let go leaves the first held, both let go a release, a finger down in the read another came up in a press with nothing else on the game's screen; with `OPENDMT3_MULTI_TOUCH=off`, or with no openDMT3 library beside it, the open fails, so the game plays the mouse as before. It reads no client data |
| `remove.sh` | openDMT3 removed three ways (**Help**'s **Uninstall** answered **Remove all**, `--uninstall`, the app list with the game open and then closed) left no install, app list line, shortcut or Run value, and the client data as its list in `backup\` says (`folder_check.py`) |

Each saves a screenshot per stage and fails at the first stage that does not happen.

### What `ingame.sh` checks

It builds `tests/e2e/windows/ingame/Dockerfile` (the Wine image with python3-xlib) the first time. Where the frames
are judged, the container needs a GPU device (WSL's `/dev/dxg` or a Linux `/dev/dri`): with none, Mesa draws the game
on the CPU, where the frame times say little about a player's PC, so the numbers are said and nothing is judged.

**The first play, on this PC: the layer's parts.**

- The bar by itself at the game's first screen, 3.0 to 3.8 s on the screen (its 3 s and its slide back up; on a busy
  machine longer by the game's frames of over 100 ms in that time, as its frame counter says).
- The pointer read through XFixes: openDMT3's dart, up and pressed.
- The pointer in the top quarter brings nothing but the handle (the mark) at the top centre.
- A click on the game and the pointer on the mark: no bar for 1.5 s after the click, then the bar. The very top edge
  brings it too.
- The X's question drops down under it (no line on the game's menus); Keep playing, and the game is still open 15
  seconds later.
- Esc and Alt+F4 do nothing. The window's close (WM_DELETE_WINDOW, as the taskbar's: `ingame/close.py`) asks the same
  question.
- The menu under its chip, Esc closing it, a toast at the top.
- Full screen to a window (its title bar and borders, none of Windows' buttons; the bar by itself after the switch,
  3.0 to 3.8 s on the screen) and back; minimise and the taskbar's restore (`ingame/restore.c`, built with the DLL's
  compiler).
- Quit the game: exit code 0, and the launcher saw it.
- Where the layer drew, read from the post-process chain's measuring dump of one frame without the layer and with it
  (`ingame/layer.py`): only in the bar's band, under the X or the menu chip, the toast's place, the mark's and the
  chip's corner, never in the middle half of the game (but for the sound panel's own place).

**Offline from `openDMT3-cmd.exe`, with the picture defaults (FSR 1 at 50, no anti-aliasing) and pacing locked to the
music.**

- The game's FREE PLAY left out (the layer's log says so), the frame rate chip in the bottom right corner where FREE
  PLAY stood, at most one frame queued, the chosen sound device opened, and what came of asking for the sound engine's
  shortest period on it (Wine keeps its own: `unchanged`, the stream let go), in the launcher's log too once the game
  closes.
- What the layer adds to the frames, judged fairly (`ingame/pace.py`): each of its parts (the chip, the bar, the
  question, the menu, a toast) shown for 8 s in turn with 8 s of nothing between, in rounds until every part is
  judged or 25 minutes are over.
  - A part is judged only on a quiet machine (the others' share of the 1-minute load average, the average less the
    test container's own CPU, under 5: `ingame/quiet.py`; each round waits for it, and the load at every judged phase
    is in the output) and next to a phase where the game alone held 60 (Wine's software renderer misses 60 by itself
    in some stretches). It passes when it held 60 there too. A judged phase that did not is confirmed by the part's
    next judged phase, in the next round, before the part fails, on the same threshold: a single stall of the machine
    (one frame of some 30 ms, its spread in the windows round it) misses one phase, what the layer adds would miss
    every one.
  - A part that did not hold 60 in two judged phases in a row, or parts not judged in the time (the machine busy, the
    game alone missing 60 next to them, or a part that missed once with no judged phase after it), fail the run at its
    end, never a pass. Its other steps still run and are checked, and the output says
    how many phases were not judged for which reason and how often the game alone held 60.
- The chip's own CPU time a frame, its updates and no GDI drawing in them, and the mark's CPU time a frame, against
  their targets (`ingame/costs.py play`).
- The menu's Show FPS hides and shows the chip; F12 turns nothing.
- In the tutorial's song, the X's question (with its line) holds the game still: two screenshots the same in the
  middle half (`ingame/still.py`), the chip hidden, the frame count the same when it goes on, the sound faded out,
  held, and played again from where it stopped with a fade in. Keep playing lets it go on; Esc does nothing.
- A minute of the song played all over the screen by a script (`ingame/player.py`: taps and held notes, the top band
  and its edge included, the pointer resting at the top edge between notes a little under the 1.5 s of quiet) never
  brings the bar on the screen; a call on purpose after 1.6 s of quiet brings it, gone about 0.7 s after the pointer
  leaves it (its 600 ms whole, then its slide up).
- Minimised, the song is held, and goes on when restored.

**Offline again, with FSR 1 at 80 and SMAA High, the Mixer on OpenAL Soft.**

- On the title screen, what each part adds to a frame as it is drawn (`OPENDMT3_LAYER_TIMING=frame`, every frame's
  chain and layer work timed whole; eight turns of 4 s with the chip and without, five with the bar, five with the
  question): the chip's median turn under 0.2 ms, the others' said (`ingame/costs.py turns`). Turns too far apart to tell,
  as other work on the machine makes them, are followed by eight more of the chip's, twice at most; still not told, the
  test fails and says so.
- Those options reach the layer and are run by its post-process chain: the frame presented is the chain's, FSR 1
  and Anime4K differ from bilinear on the same frame, and the screen shows the chain's output where the game holds still
  (`ingame/picture.py`).
- The game's sound goes through DSOAL and OpenAL Soft, which PLAY put beside the library; when the game closes the
  launcher's log says OpenAL Soft mixed it, and the game's exit code is 0.

**Offline, with NVIDIA NIS and SMAA Ultra.** The only play with the safety net on: on Wine's software renderer a busy
machine makes it step FSR 1 down, and its toast would be one more part on the screen than the steps above check.

- The safety net steps the chain down to bilinear, its toast shows, the frames are 60 a second evenly again, and the
  steps are in the launcher's log. On the GPU it leaves the heaviest choice as it is, and that holds 60
  ([below](#wine-on-the-gpu)).

## CI

`.github/workflows/ci.yml` runs on every push to `main`, every pull request and a release's tag (`release.yml`), with no
game files and no screen. A maintainer runs each job on a Linux PC the same way before it goes in: its run blocks as
they are, on a clean copy of the commit, in containers where the job uses a runner's own tools. Every action from
elsewhere is pinned by its commit, with its release in a comment (`actions/checkout@<commit> # v5.1.0`): a tag moved
later never runs here (`tests/test_release_notes.py` checks each).

| Job | Runs | The same on a Linux PC |
|---|---|---|
| `test` | The unit tests on Python 3.10 and 3.12 with the site's libraries at the image's versions, the boundary test, pyflakes | Each block in the official `python:3.10-bookworm` and `python:3.12-bookworm` images (Tk inside and no screen, as on the runner) |
| `native` | The card reader library and its notices (`native/cardreader/build.sh`), its native tests under Wine (`test.sh`), the official 7-Zip for Windows (`packaging/windows/sevenzip.sh`), DSOAL and OpenAL Soft with their notices (`native/openal/build.sh`), handed to `windows` | The same commands: they run in containers already |
| `ui` | The launcher's screens, both languages at three sizes, every size with 0 problems (`tests/e2e/ui/run.sh`) | The same command |
| `web` | The site's pages, the upload fields and the forms (`tests/e2e/web/run.sh`) | The same command |
| `server` | The server's image built, every part's license text in it (`packaging/docker/check_licences.py`), started, `/health` and the site answering with this version, running as its own user; the Helm chart linted and rendered; `./dmt3 expose` (`tests/e2e/expose/run.sh`) with that image | The same commands |
| `windows` | On `windows-latest`: the unit tests of `tests/core`, `tests/client` and `tests/server` and of the license and release scripts with Windows' own paths, files and processes (`tests/e2e/windows/unit_tests.py`: every test on Windows itself; under Wine it leaves out what Wine cannot show, and says why), then the launcher built with PyInstaller with `native`'s parts, its licenses gathered, and started with `--version` and `--inspect` on a made-up folder (`tests/e2e/windows/built_launcher.py`) | The same commands with the build machine's Windows Python under Wine (`opendmt3-winbuild:local`, a virtual screen and a UTF-8 locale inside), the pins checked against the job's |

## Wine on a Korean Windows

`OPENDMT3_WINE_LANG=ko_KR.UTF-8` runs the Wine tests that run the launcher's installer (`install_and_play.sh`,
`play_a_song.sh`, `offline_play.sh`, `ingame.sh`, `remote_play.sh`, `setup_over.sh`, `repair.sh`) on a Windows shown in
Korean: Wine takes Windows' language and its code page (949) from the container's locale. The installer and the
launcher then speak Korean, and the tests find the installer's window under either title
(`tests/e2e/windows/installer_window.sh`). `OPENDMT3_E2E_NAME` names each of those tests' containers, so a run beside
another (an English one) never takes its container.

## Wine on the GPU

In `packaging/wine` Mesa's llvmpipe draws every frame on the CPU: the client is a 32-bit program, classic Wine runs it
on 32-bit Mesa, and WSL's D3D12 library, which Mesa's d3d12 driver draws through, is 64-bit only. The frame times
those tests see are a software renderer's, on a CPU the rest of the machine shares. On WSL 2 with a graphics card,
`OPENDMT3_WINE_GPU=1` runs `install_and_play.sh`, `play_a_song.sh` and `ingame.sh` on the GPU image instead
(`tests/e2e/windows/gpu.sh`); CI and the Windows build keep the CPU image.

- `tests/e2e/windows/gpu/Dockerfile` builds Wine 11.0, the CPU image's release, from its source in WoW64 mode (32-bit
  Windows programs on a 64-bit Unix side), so the game's OpenGL reaches the 64-bit d3d12 driver. A GPU run builds it
  the first time (about 15 minutes).
- The container gets WSL's GPU read only: `/dev/dxg`, `/usr/lib/wsl/lib` and `/usr/lib/wsl/drivers` (WSL's D3D12
  loads the card's own driver from there), with `LD_LIBRARY_PATH=/usr/lib/wsl/lib` and `GALLIUM_DRIVER=d3d12` as WSLg
  sets them, and no core dumps (WSL would copy each into Windows' temporary folder). The screen is still the
  container's virtual one: each frame is drawn on the card and read back to it, and nothing shows on the Windows
  desktop.
- A run fails when the game's own process does not draw through WSL's D3D12 (its memory holds WSL's `libd3d12` and it
  has `/dev/dxg` open), so a GPU run that fell back to the CPU never passes.
- `ingame.sh` judges the pacing and the parts' costs there (the container has a GPU device), and its last play checks
  what a GPU must do with the heaviest choice: NIS with SMAA Ultra holds 60 evenly and the safety net leaves it as it
  is.

Three settings of the image keep the frame times and the layer's costs the game's own rather than Wine's way there:

- Wine's WoW64 OpenGL copied the whole 512 KB of wined3d's streaming buffer in from the driver's write-combined
  mapping and back for every `DrawPrimitiveUP`, about 1.2 ms a draw on WSL's GPU, and the game and the layer draw
  nearly everything that way. `wine-wow64-gl-flush.patch` copies only the flushed ranges of a write-only map, at the
  flush (500 draws a frame: 582 ms before, 9 ms after).
- The prefixes draw through GLX, not EGL (`UseEGL=N`): Mesa puts a frame on the virtual screen three times faster that
  way (8.3 against 27.5 ms for a 1920x1920 window).
- Direct3D has no command thread (`csmt=0`): WoW64's OpenGL has no buffer storage, so with that thread every
  `DrawPrimitiveUP` waited for it, and the layer's own CPU time was 135 to 340 us a part (2 to 8 on the CPU image);
  without it, 6 to 19 us, the frames as even.

| Command | Does |
|---|---|
| `tests/e2e/windows/gpu/check.sh OUT_DIR` | A 32-bit Direct3D 9 program (`d3d9probe.c`) on the GPU image, on the same image without the GPU and on the CPU image: passes when the GPU's OpenGL renderer names D3D12, the known picture is right at all 80 points, the GPU's frame equals llvmpipe's in every pixel and each screen shows what was drawn (2 minutes) |
| `OPENDMT3_WINE_GPU=1 tests/e2e/windows/ingame.sh ...` | The test as in the table above, on the GPU (the same for `install_and_play.sh` and `play_a_song.sh`; the containers are named `odt3-gpu-*`, so they never take a CPU run's) |
| `[OPENDMT3_WINE_GPU=1] [SCREEN=WxH] tests/e2e/windows/gpu/measure.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS] [RUN...]` | The same scenes on either renderer at one screen size, the real client started as a guest on its title screen: what draws it, what showing a frame costs by itself, the game alone (its own limiter, and as fast as it goes), openDMT3 at each picture choice, each part of the layer in turns, the picture's GPU time by pass at every choice, kept and filled, in one start of the game (`passes`; 35 minutes in all up to here), and the frame rate chip with the limiter out, where its number changes at every count (`chip`, a minute and a half: its uploads' times, and the layer's textures made at its first frame). `python3 tests/e2e/windows/gpu/measure.py compare OUT_DIR` puts the sessions side by side; `measure.py passes OUT_DIR [BEFORE_DIR]` tables the passes runs, or two builds' before and after |
| `[OPENDMT3_WINE_GPU=1] [PRESSES=80] tests/e2e/windows/gpu/song.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS] [VAR=VALUE...]` | A whole song as a guest, the layer at a player's defaults (locked to the music, FSR 1 at 50) and the variables given, on an image whose sound goes to PulseAudio's null sink (`gpu/sound/Dockerfile`), which plays in real time, so the music lock holds the song at 60 a second (ALSA's null device, the other tests' sound, runs its play cursor ahead of real time): every frame's length, the music against the frames at its stop, and PRESSES presses (none after the song) timed from each press's message to its frame done on the GPU, with the parts the layer gives (to the game's read of it, from the read to the present, from the present to done); `song.py OUT_DIR` turns a run into its numbers (`results.json`), and `song.py compare A_DIR[,A_DIR...] B_DIR[,B_DIR...]` pools two sides' presses for their medians and the difference's 95 % interval; 7 minutes a run |
| `[OPENDMT3_WINE_GPU=1] [OFFSET_MS=80] [OPENDMT3_E2E_REFRESH=HZ] tests/e2e/windows/gpu/judge.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS]` | Two runs of `holds.sh`'s play (the guest's tutorial, then a song), the layer pressing each plain note itself (`OPENDMT3_PRESS_LATE`) MS after its time and on it, in turn, the song's presses judged (the tutorial plays itself: a note there is judged on its own once the count shown is past it): with an audio offset of MS the first judged on time and the second MS early, with none the first MS late and the second on time (`line.py presses`: within a frame after the time expected, the distance the game took the count it judged less the note's), and the count the line and the notes are drawn by MS behind the score's own with the offset and the score's own with none (`line.py lag`, within half a tick); with `OPENDMT3_E2E_REFRESH` the virtual screen at that rate (the song states at it with the native rate), and `native.py presses` compares two such judgings, at 60 and at the rate: every note at the same level or at the one its judged distance gives (the judge's windows the same), each press read no later after its time; 15 minutes |
| `[OPENDMT3_WINE_GPU=1] [HOLDS="32 50"] [MINIMISE=68] [VSYNC=off] [AFTER_S=N] [OPENDMT3_E2E_NOOP=1] [OPENDMT3_E2E_CPUS=N] tests/e2e/windows/gpu/holds.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS] [VAR=VALUE...]` | `song.sh`'s tutorial and song with no presses, held still under the question and minimised at those seconds into each music, the score watched (`OPENDMT3_LINE_WATCH`): `line.py holds` judges each hold (the score counted no more time across it than the music played, and a tick) and gives how far it moved the score against the music over 2 s each side; `OPENDMT3_E2E_NOOP=1` on the CPU image draws nothing (Mesa's no-op driver: the game's own work, not llvmpipe's, sets its speed) and `OPENDMT3_E2E_CPUS` gives the container that many processors, `VSYNC=off` turns the game's own VSync off in its copy, `AFTER_S` keeps the game that many seconds after the song's music stops (its state ends half a second later); 10 minutes a run |
| `[RATES="120 144 240"] [RUN60=DIR] [NATIVE_VARS="VAR=VALUE ..."] [NATIVE_MINIMISE=SECONDS] [VSYNC=off] [OPENDMT3_WINE_GPU=1] [OPENDMT3_E2E_NOOP=1] tests/e2e/windows/gpu/native.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS]` | Runs of `holds.sh`'s play with every plain note pressed on its time, the watch reading the state, the song HUD's phase, four of the song's visual players, the judge's counts by level and its longest combo, one HUD player's drawn values and its lists (`OPENDMT3_WATCH`): one with a display that says no rate (every state at 60), then one at each of RATES Hz (`OPENDMT3_REFRESH`: the song states at that rate, whole or a display's exact one such as 119.88, every state at 60 under 62; 120 unless given; RUN60 an earlier run at 60 to judge against, not made again; NATIVE_VARS more of the layer's variables for every run, `OPENDMT3_REFRESH_AT=SECONDS:HZ` a change of the display's rate during it, judged at both rates; NATIVE_MINIMISE the game minimised that many seconds into the song's music and brought back, `holds.sh` judging the hold), with VSYNC=off the game's own VSync off in every run; `native.py` judges each rate's run against the one at 60: the rate each said and ran at, the HUD's cycle and each player's runs as long in ms at RATE as at 60 within a frame of each, the song's end from its music's start within two frames of each (both its ends are seen at a frame), its counts and longest combo the same, and every note at the same level or at the one its judged distance gives (the judge's windows the same), each press read no later after its time, the HUD player's drawn values on its steps bit for bit 60's and within its steps between them (a client of another build: every state at 60 said once with the place found otherwise, the smooth line on above 61 Hz with VSync); 10 minutes a run |
| `tests/e2e/windows/gpu/smooth.py SMOOTH_CSV LINE_CSV [HEIGHT] [REFRESH]` | A run's smooth line read back (`holds.sh` with `OPENDMT3_NATIVE=off` and a display above 60 Hz, `OPENDMT3_SMOOTH_WATCH` and `OPENDMT3_LINE_WATCH`): the sub-frames a second, a sub-frame's time on the processor and on the GPU (median, slowest 1 %), and where each put the line against the line through the game's own frames as they were presented, in pixels at HEIGHT lines (4K unless given), a tempo change between two frames counted apart; then every frame's sub-frames at REFRESH Hz (240 unless given) as the smooth line places them from the frame's own state, drawn or not, measured the same way (each tempo change among them), that model against the sub-frames drawn, how old each frame's reading of the score's clock was, and the same sub-frames from each frame's count at its update's own time; seconds |
| `tests/e2e/windows/gpu/strip.py STRIP_DIR OUT_PNG [BAND]` | A run's strip (`OPENDMT3_SMOOTH_STRIP`): the band of the line's row where it moved most, each picture's one under another in the order of their refreshes (the game's own frame marked white at the left, its sub-frames grey), into one PNG, and the line's place and step in each, the steps' median into a sub-frame and into the game's own frame; seconds |
| `python3 tests/e2e/windows/gpu/line.py chart LINE_CSV...` | A run's chart read back (`holds.sh` with `OPENDMT3_LINE_WATCH`): how evenly its clock and the judgement line went from frame to frame, and how far each song's chart was from its music in its first and in its last quarter |
| `[OPENDMT3_WINE_GPU=1] [SIZES="WxH@DPI ..."] [HEAVY=1] tests/e2e/windows/gpu/sizes.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS]` | The screen sizes players have, each at the Windows scaling a PC of it has by default (1920x1080 at 100 %, 2560x1440 at 125 %, 3840x2160 at 150 %, 3440x1440 at 100 % with bars beside the picture, 2560x1600 at 150 % with bars over and under it), on `song.sh`'s image: for each, a start drawn at the game's 1280x768 (every upscale filter measured on the title, the layer's parts made by the pointer at their places and shot with their costs, the pointer's points read back as the game pixels under them, the dart's size, a window from the chip at two sizes and back, minimise and back) and one drawn at the screen's size (every anti-aliasing, a window, at 3840x2160 five switches and a lost device the game must reset), each then TOUCH to START and the guest's tutorial (the defaults and the heaviest choice measured, the question with its line, the 3, 2, 1 and Quit the game shot); then two starts at 3840x2160 with the heaviest choices as a player has them (SSAA 4x with the textures enlarged, the bars' blurred picture, more saturation and the flip model at 200 %, Anime4K at 100 %) through five switches and two sizes of the window. The process's address space and the device's texture memory every 10 s (`OPENDMT3_MEMORY_WATCH`), the card's memory in use and its clocks beside them. `sizes.py report OUT_DIR` judges every start (`summary.md`, `results.json`): attached at its size and scaling, every act answered, every pointer point right, the dart's size, the defaults holding 60 on a quiet machine, nothing failing to be made, the frames going on after every change, and the layer's words drawn at the screen's pixels at every size; each choice's frame time, GPU time by pass and the parts' costs, the layer's measures in millimetres beside Windows' own text, and the memory said; 70 minutes on the GPU |
| `OPENDMT3_WINE_GPU=1 tests/e2e/windows/gpu/measure.sh ... pictures:keep pictures:fill` with one build, again with the other and `PICTURE_SOURCE=` the first run's session, then `python3 tests/e2e/windows/gpu/pictures.py A_DIR B_DIR` | The chain's measuring dump of frames of the title screen (`PICTURE_FRAMES`, 1800 and 2400 by default) with every filter and anti-aliasing, kept and filled. The title's animation is not at the same picture at a frame number in two runs, so the second run takes the first's game picture of each frame in place of its own (`OPENDMT3_POSTFX_SOURCE`); `pictures.py` holds the two runs' dumps against each other: the game's own frame must be the same in both, then each picture's pixels that differ, the largest difference and the PSNR (exit 0 only when all are the same) |

What a player's PC does not have, and so what the numbers below hold besides the game's and openDMT3's own work:
Direct3D 9 goes through wined3d to OpenGL, Mesa and D3D12, each call on the CPU; and every frame shown is read back
from the card and copied to the virtual screen (the `present` run measures that alone). The GPU's timestamps are of
that translated work, so they bound the card's own time from above. Wine's own frame times (`+frametime`, the only
clock when the layer is not loaded) spread wider than the layer's counter on the same frames (`both-clocks`), so the
game's own limiter is also timed by the layer's counter, with openDMT3's lightest picture (`own-steps`). And the tests'
sound card is ALSA's null device, whose clock is not real time: while a song's music lock runs, the frames follow it
to 65 to 79 a second on either image (60 with a PulseAudio null sink); the title screen, where every number below was
taken, has no song.

A GPU's time for a pass scales with its shader clock, and an NVIDIA card keeps that clock at a few hundred MHz under a
load as light as this game's (an RTX 4090 at 225 MHz, against 2535 when it boosted during these runs and 3120 at most;
its memory at its full 10501): a pass measured there takes about eleven times what it takes at 2535, and the card raises
its clock when frames need it. On the GPU, `measure.sh` reads the card's clocks twice a second (`gpu/clocks.py`, through
WSL's `nvidia-smi`) and the passes tables give each phase's median shader clock. Every step's time there is the gap
between its timestamp and the one before it, so it holds one timestamp's own cost (the `Two timestamps` column), and the
`Empty pass` column is what a pass costs before its own work (one pixel drawn).

### What it measured

On 2026-11-12, an NVIDIA GeForce RTX 4090 (Windows driver 621.01) under WSL 2, the game's title screen as a guest.
The frame rates and the layer's parts were measured with a build whose picture chain still copied the game's frame
once more than this release's: the GPU columns on the GPU image as above, the CPU columns on the CPU image. The PC
was shared with other work, so each row has the cores the test's container used and the 1-minute load
average at the edges of its 30 s. The game alone is timed by Wine's own clock, every other row by the layer's counter.
"Chain span" is the post-process chain between its two timestamps on the GPU's clock (llvmpipe's are left out: they
are not where its work is done). For a part, "adds a frame" is what it adds to a frame's chain and layer work with
`OPENDMT3_LAYER_TIMING=frame` (the median of four turns), "its timestamps" its own GPU time with
`OPENDMT3_LAYER_TIMING=on`, and the frames while it shows come from the run that disturbs them least (the frame timing
on the GPU, the timestamps on the CPU).

#### Frame rates and the layer's parts, 1920x1080

| Scene | GPU fps | GPU spread, 99 % (ms) | GPU chain span (us) | GPU cores, load | CPU fps | CPU spread, 99 % (ms) | CPU cores, load |
|---|---|---|---|---|---|---|---|
| showing a frame, nothing drawn (the test's own cost) | 315 (3.17 ms a frame) | - | - | 5 | 278 (3.59 ms a frame) | - | 24 |
| the game alone, its own 60 | 59.7 | 2.59, 21.7 | - | 0.3, 4-3 | 59.7 | 2.40, 21.4 | 5.0, 15-12 |
| the game alone, uncapped | 251.8 | 0.95, 7.6 | - | 0.7, 3-3 | 118.3 | 0.78, 11.4 | 9.9, 12-14 |
| openDMT3 defaults (the layer's counter) | 60.0 | 0.00, 16.8 | 571 | 0.5, 4-4 | 57.3 | 1.48, 21.0 | 14.1, 14-17 |
| the game's own limiter, openDMT3's lightest picture | 59.7 | 2.33, 20.6 | 88 | 0.4, 4-6 | 59.7 | 2.16, 20.6 | 6.1, 12-11 |
| openDMT3 defaults, uncapped | 226.8 | 0.77, 7.2 | 364 | 0.6, 6-4 | 56.2 | 1.55, 21.9 | 14.1, 14-18 |
| openDMT3 defaults (FSR 1, no AA) | 60.0 | 0.01, 16.8 | 559 | 0.5, 9-16 | 56.2 | 1.61, 21.6 | 13.5, 13-19 |
| Smooth (bilinear) | 60.0 | 0.00, 16.8 | 88 | 0.4, 12-8 | 60.0 | 0.00, 16.8 | 6.8, 13-15 |
| NIS | 60.0 | 0.01, 16.8 | 746 | 0.4, 5-3 | 47.1 | 2.35, 28.6 | 13.4, 17-24 |
| FSR 1 + FXAA | 60.0 | 0.00, 16.8 | 664 | 0.5, 3-5 | 32.8 | 3.92, 39.1 | 12.8, 25-32 |
| FSR 1 + SMAA Low | 60.0 | 0.01, 16.8 | 726 | 0.5, 6-29 | 38.2 | 1.96, 31.1 | 14.5, 39-34 |
| FSR 1 + SMAA Medium | 60.0 | 0.00, 16.8 | 754 | 0.5, 28-19 | 30.6 | 3.50, 40.0 | 12.5, 25-32 |
| FSR 1 + SMAA High | 60.0 | 0.01, 16.8 | 813 | 0.5, 12-8 | 31.6 | 2.02, 37.2 | 17.2, 25-21 |
| FSR 1 + SMAA Ultra | 60.0 | 0.01, 16.8 | 866 | 0.5, 6-4 | 27.2 | 2.17, 41.5 | 18.5, 19-18 |

| Part | GPU: adds a frame | GPU: its timestamps (us) | GPU fps (spread) while shown | CPU: adds a frame | CPU fps (spread) while shown |
|---|---|---|---|---|---|
| chip | -3 us | 47 | 60.0 (0.01) | +244 us | 58.3 (1.33) |
| bar | +185 us | 94 | 60.0 (0.00) | +241 us | 57.2 (1.59) |
| menu | +97 us | 121 | 60.0 (0.01) | +493 us | 57.1 (1.82) |
| question | +71 us | 120 | 60.0 (0.01) | +477 us | 54.8 (2.81) |
| toast | +1 us | 66 | 60.0 (0.01) | +174 us | 54.4 (1.82) |
| nothing but the mark | 1221 us whole | 24 | 60.0 (0.01) | 8688 us whole | 57.6 (1.36) |

#### Frame rates and the layer's parts, 3840x2160

| Scene | GPU fps | GPU spread, 99 % (ms) | GPU chain span (us) | GPU cores, load | CPU fps | CPU spread, 99 % (ms) | CPU cores, load |
|---|---|---|---|---|---|---|---|
| showing a frame, nothing drawn (the test's own cost) | 107 (9.30 ms a frame) | - | - | 2 | 92 (10.91 ms a frame) | - | 33 |
| the game alone, its own 60 | 59.6 | 2.46, 21.5 | - | 0.6, 3-2 | 54.8 | 6.88, 52.3 | 7.7, 23-22 |
| the game alone, uncapped | 87.8 | 1.54, 16.3 | - | 0.7, 3-3 | 63.9 | 8.47, 63.7 | 9.3, 17-19 |
| openDMT3 defaults (the layer's counter) | 60.0 | 0.09, 16.8 | 1637 | 0.7, 4-3 | - | - | - |
| the game's own limiter, openDMT3's lightest picture | 59.7 | 2.23, 20.8 | 285 | 0.5, 3-3 | - | - | - |
| openDMT3 defaults, uncapped | 80.3 | 1.15, 15.5 | 1118 | 0.7, 2-2 | - | - | - |
| openDMT3 defaults (FSR 1, no AA) | 60.0 | 0.21, 17.2 | 1759 | 0.7, 2-3 | - | - | - |
| Smooth (bilinear) | 60.0 | 0.01, 16.8 | 284 | 0.7, 2-2 | - | - | - |
| NIS | 60.0 | 0.12, 16.9 | 1694 | 0.7, 2-2 | - | - | - |
| FSR 1 + FXAA | 60.0 | 0.13, 16.9 | 1596 | 0.7, 2-2 | - | - | - |
| FSR 1 + SMAA Low | 60.0 | 0.20, 17.2 | 1882 | 0.7, 3-3 | - | - | - |
| FSR 1 + SMAA Medium | 60.0 | 0.32, 17.5 | 1814 | 0.7, 3-4 | - | - | - |
| FSR 1 + SMAA High | 60.0 | 0.77, 18.9 | 1858 | 0.7, 5-5 | - | - | - |
| FSR 1 + SMAA Ultra | 60.0 | 0.23, 17.2 | 1835 | 0.7, 5-4 | - | - | - |

| Part | GPU: adds a frame | GPU: its timestamps (us) | GPU fps (spread) while shown | CPU: adds a frame | CPU fps (spread) while shown |
|---|---|---|---|---|---|
| chip | +239 us | 37 | 59.5 (0.94) | - | - |
| bar | +521 us | 85 | 60.0 (0.35) | - | - |
| menu | +292 us | 110 | 59.9 (0.64) | - | - |
| question | +525 us | 96 | 60.0 (0.96) | - | - |
| toast | +98 us | 39 | 60.0 (0.37) | - | - |
| nothing but the mark | 2084 us whole | 18 | 60.0 (0.46) | - | - |

What they say:

- The game is light. Without openDMT3 and with its limiter out it runs at 252 frames a second on the GPU at 1080p and
  118 on llvmpipe, which takes 10 cores for it.
- What made the Wine tests miss 60 is openDMT3's picture chain on the CPU. At 1080p FSR 1 takes llvmpipe 13.5 cores
  and gives 56 frames a second, NIS 47, every anti-aliasing choice 27 to 38; Smooth alone holds 60 there. At 4K the
  game alone does not hold 60 on llvmpipe (55, 64 uncapped).
- On the GPU every picture choice holds 60.0 on under a core: with a spread of 0.01 ms or less at 1080p, 0.01 to
  0.8 ms at 4K. The chain spans 0.09 ms (Smooth) to 0.87 ms (FSR 1 with SMAA Ultra) of the GPU's clock at 1080p and
  0.28 to 1.9 ms at 4K; openDMT3's defaults take about 0.4 ms of a frame in all at 1080p (227 frames a second
  uncapped against the game's 252).
- The layer's parts take the GPU 0.02 to 0.12 ms each by their timestamps, at either size, and every part shows at
  60 frames a second; on the CPU they add 0.17 to 0.49 ms to a frame's work at 1080p and the frames stay at the
  chain's 54 to 58.
- The client's own limiter, timed by the same counter, gives 59.7 frames a second with a spread of 2.2 to 2.3 ms and
  5 % of its frames over 20 ms on either renderer; openDMT3's clock, 60.0 with 0.00 to 0.2 ms on the GPU.
- At 4K showing a frame takes 9.3 ms here by itself (the frame read back from the card and copied), which a Windows PC
  does not spend: the game's uncapped rate falls to 88, and 1 to 3 % of the frames of the heavier choices pass 20 ms.
- With Wine's own default, a Direct3D command thread, the GPU path needed a quiet machine for its spread and the
  layer's parts cost 0.14 to 0.34 ms of CPU each: the image turns that thread off (above).

#### The picture's GPU time by pass, before and after

The build before the picture's GPU work changed was measured first by its `passes` run, on a card that held its
resting 225 MHz in nearly every phase (a few at 4K ran at 248 to 330, and the card has two states at 225 that differ
by about 15 %). By the time the build after was ready, other programs were using the card and moved its clock between
225 and 2760 MHz, which moves every pass's time more than the change did; so the two were held against each other in
one run of the game, with a build made for that and not kept: it ran the old paths and the new every other frame,
each side's steps on its own line, so both met the same clocks and load to the frame (the passes nothing changed came
out at 0.98 to 1.00 of each other). Each step's new over old, the median over every phase of the size that ran it
(each choice kept and filled, twice):

| Step | 1920x1080 | 2560x1440 | 3840x2160 |
|---|---|---|---|
| EASU: its lengths' pass and its own, against its one pass before | 0.88 | 0.79 | 0.72 |
| EASU's own pass alone | 0.69 | 0.68 | 0.67 |
| SMAA's edges (they mark the stencil now) | 1.13 | 1.10 | 1.14 |
| SMAA's weights (only where the stencil says an edge is) | 0.56 | 0.57 | 0.57 |
| SMAA's blend | 0.98 | 0.98 | 0.99 |
| An empty pass (the triangle from the vertex buffer) | 0.96 | 0.96 | 0.98 |
| The bars (one clear) | 1.00 | 1.00 | 1.00 |
| RCAS, bilinear, NIS's edges and scaler (unchanged) | 0.99 to 1.00 | 0.98 to 1.00 | 0.98 to 1.00 |

EASU's lengths' pass takes about 80 us at 225 MHz at every size: it draws two 32-bit floats for each of the game's
texels whatever the window's size, so it pays back more as the window grows. A first version kept the directions too
(four floats a texel): its pass took as long to write as it saved at 1920x1080.

Each choice's chain (the bars and its passes; the layer, the glass and the game's own frame left out) before, as the
`passes` run measured it at 225 MHz, and after, each of its steps times its new over old above (us; FXAA and the
sharp bilinear were not in the alternating run and count as unchanged):

| Choice | Shape | 1920x1080: before, after | 2560x1440: before, after | 3840x2160: before, after |
|---|---|---|---|---|
| AMD FSR 1 (the default) | Keep | 536, 487 (-9 %) | 965, 809 (-16 %) | 1554, 1210 (-22 %) |
| AMD FSR 1 (the default) | Fill | 554, 499 (-10 %) | 988, 819 (-17 %) | 2132, 1645 (-23 %) |
| FSR 1 + FXAA | Keep | 608, 562 (-8 %) | 1082, 925 (-14 %) | 1513, 1197 (-21 %) |
| FSR 1 + FXAA | Fill | 628, 577 (-8 %) | 1109, 942 (-15 %) | 1734, 1362 (-21 %) |
| FSR 1 + SMAA Low | Keep | 692, 616 (-11 %) | 1179, 988 (-16 %) | 1743, 1370 (-21 %) |
| FSR 1 + SMAA Low | Fill | 802, 712 (-11 %) | 1201, 1001 (-17 %) | 1830, 1430 (-22 %) |
| FSR 1 + SMAA Ultra | Keep | 938, 791 (-16 %) | 1305, 1061 (-19 %) | 1902, 1474 (-22 %) |
| FSR 1 + SMAA Ultra | Fill | 930, 785 (-16 %) | 1117, 906 (-19 %) | 1932, 1492 (-23 %) |
| NVIDIA NIS | Keep | 565, 564 (+0 %) | 1012, 1007 (-1 %) | 1640, 1641 (+0 %) |
| NVIDIA NIS | Fill | 565, 563 (+0 %) | 1091, 1085 (-1 %) | 2223, 2224 (+0 %) |
| Smooth | Keep | 112, 111 (-1 %) | 168, 167 (-1 %) | 315, 315 (+0 %) |
| Smooth | Fill | 98, 97 (-1 %) | 129, 128 (-1 %) | 294, 294 (+0 %) |
| Off | Keep | 123, 123 (+0 %) | 168, 168 (+0 %) | 314, 314 (+0 %) |
| Off | Fill | 99, 99 (+0 %) | 132, 132 (+0 %) | 296, 296 (+0 %) |

What they say:

- On this card, at the clock this game leaves it at, the chain takes 0.1 ms (Smooth, Off) to 0.8 ms (FSR 1 with SMAA
  Ultra) of a 16.7 ms frame at 1920x1080 and 0.3 to 2.2 ms at 3840x2160; the game's own frame takes the card about
  0.2 to 0.3 ms. At the card's boost clock each is about an eleventh of that.
- The default, FSR 1, now takes 9 % less at 1920x1080, 16 % at 2560x1440 and 22 % at 3840x2160; SMAA's
  weights about 44 % less at every size, its edges 10 to 14 % more for the stencil they mark, so SMAA's three passes
  together 15 % (Low) to 26 % (Ultra) less. NIS, Smooth and Off are as they were: the vertex buffer saves 2 to 4 % of
  a pass's fixed cost, which their times hardly show, and the one clear of the bars nothing the card's timestamps show
  (it is one call fewer on the CPU).
- NIS's scaler is now the heaviest single pass (0.48 ms at 1080 lines, 1.8 ms at 2160): it reads 36 of the game's
  pixels for each pixel of the window, as the reference's compute shader reads them from its tiles.
- A timestamp costs about 10 us of the card's time here and an empty pass about 25 (Wine's Direct3D over OpenGL over
  D3D12): each step's time holds one timestamp, and a pass's own work is its time less about 25 us.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/chart-passes-dark.svg">
    <img alt="The picture's passes on the graphics card, each choice's time a frame at 1920x1080 and at 3840x2160, of the 16.7 milliseconds a frame has at 60 a second: Off 0.12 and 0.31 milliseconds; Smooth 0.11 and 0.32; AMD FSR 1, the default, 0.49 and 1.21; NVIDIA NIS 0.49 and 1.36; FSR 1 and FXAA 0.56 and 1.20; FSR 1 and SMAA Low 0.62 and 1.37; FSR 1 and SMAA Ultra 0.79 and 1.47. An RTX 4090 held at its resting 225 MHz under WSL 2 through Wine; at its boost clock each takes about an eleventh of that" src="images/chart-passes-light.svg" width="100%">
  </picture>
</p>

#### The pictures, before and after

`pictures:keep` and `pictures:fill` with the build before, then with the build after given its session
(`PICTURE_SOURCE`), at 1920x1080 and 3840x2160, frames 1800 and 2400 of the title screen: 34 pictures a run held
against each other by `pictures.py`, the game's own frame the same in both. Every anti-aliasing at the game's size
(FXAA, SMAA Low to Ultra), Off, Smooth and NIS (its edge map in half floats and in floats) came out the same to the
pixel, kept and filled, at both sizes. The pictures with FSR 1 (FSR 1 alone, each anti-aliasing enlarged by it, the
picture as shown and with the layer over it) differ in at most 2 pixels of a frame by 1 level of 255 at 1920x1080
(PSNR 113 dB and more) and in 2 to 10 pixels by 1 or 2 levels at 3840x2160 (109.5 dB and more): the old shader's
compiled code summed each corner's two lengths in another order (the game's D3DX9_40 fused one of them), and the
lengths, now from their own pass, are summed in another again, which turns a rounding at a few edges.

#### NIS, SMAA's edge pass and the layer's textures, before and after

The next round, measured the same way (the old paths and the new every other frame in one run of the game, each
choice kept and filled, twice), on a card that held 225 MHz in every phase; the steps nothing changed came out the
same to the microsecond. The times are the medians over the phases, in us:

| Step | 1920x1080: before, after | 2560x1440: before, after | 3840x2160: before, after |
|---|---|---|---|
| NIS's scaler at the window's size (36 of the game's pixels read for each of its own before; six column sums now) | 539, 290 (-46 %) | 955, 502 (-48 %) | 2097, 1018 (-51 %) |
| NIS's scaler down the game's columns (new: the game's width by the window's height) | 99 | 126 | 185 |
| The two together against the one pass before, kept and filled | 0.74, 0.72 | 0.67, 0.65 | 0.60, 0.56 |
| NIS's chain, kept (the bars, the edge map, the scaler) | 632, 495 (-22 %) | 1022, 714 (-30 %) | 2194, 1357 (-38 %) |
| NIS's chain, filled | 635, 475 (-25 %) | 1079, 726 (-33 %) | 2199, 1256 (-43 %) |
| SMAA's edges (the picture read with the point filter, not the linear one) | 74, 63 (-16 %) | 74, 62 (-17 %) | 74, 62 (-16 %) |
| FSR 1 with SMAA Ultra, kept | 786, 773 (-2 %) | 1057, 1047 (-1 %) | 1840, 1825 (-1 %) |
| FSR 1, Smooth (unchanged) | 531, 531 and 126, 125 | 805, 804 and 171, 169 | 1596, 1597 and 317, 318 |

NIS's scaler filters six of the game's rows down each of six columns, then the six sums across. The sum down a column
is the same for every pixel of a window's row that reads the column (8 of them at 1080 lines, 17 at 2160), so it is
worked out once for each of the game's columns in each of the window's rows, into one 32-bit float, and the scaler
reads six sums. The 24 pixels of the game its four directions' filters use between them are read once, and only
where the edge map gives one of them weight. NIS is lighter than FSR 1 at every size now, and EASU's own pass is the
heaviest single pass again (0.31 ms at 1080 lines, 1.14 at 2160).

The saving is in the pixels off an edge, most of any picture (the numbers above are the title screen's). With every
direction's filter forced for every pixel in both builds (made for this, not kept), the one pass took 873 us at
1920x1080 kept and the two together 919 (1.05; filled 1022 and 1064): a picture that was nothing but edges would
cost 5 % more than it did. llvmpipe runs both sides of every branch for every pixel, so every picture is that one to
it: with the limiter out it drew 53 to 57 frames a second with the old pass and 51 to 52 with the new two at
1920x1080 (the old and the new by turns in one run, 8 s each, three times), so NIS's rows in the tables above are
about 6 % lower on llvmpipe now. A form in which each direction read its own 12 or 14 pixels measured the same as
this one on the card and 45 to 49 frames a second on llvmpipe, and was left out.

The pictures: both builds' 34 pictures of each run, kept and filled, at 1920x1080 and 3840x2160 on the card and
at 1920x1080 on llvmpipe, the same to the pixel (204 of 204; NIS's column sums are the old shader's own sums in its
own order, and SMAA's edge pass reads whole pixels either way).

The layer's textures (`measure.sh ... chip`: the chip on, the limiter out and VSync off, so its number changes at
every count): each part's textures were made when the part first showed, in the frame that showed it. On the card
the chip's first two seconds held 4 uploads at 221 us each (0.3 to 1.2 ms for the first in other runs, and 23 ms in
one whose card another program was using), against 12.5 us for an update after; on llvmpipe 24 against 8 us. Every
part's textures are now made when the layer first draws at a size (the game's loading, each change of the window),
as large as the part gets there, filled and drawn once unseen: 10.5 ms on the card and 85 ms on llvmpipe in that one
frame, the chip's first uploads 11.6 us (15.8 on llvmpipe) and its updates 12.2 (6.5), and no texture made while the
game plays (`ingame.sh` fails on one). Uploading only the part of a picture that changed was measured and left out:
written into a copy in system memory and handed over with `UpdateTexture`, an update took 2.8 ms on llvmpipe
against 8 us, because the copy waits for the frame still being drawn that reads the texture; a picture that changed
goes up whole through a lock that never waits (the chip's is 30 KB at 1080 lines), and a part's glass, which changes
only with the window's size, apart from its words.

#### The game drawn at the screen's size

On 2026-11-13, the same card, the game as a guest from its title through the mode select and the song select to its
first song, once drawn at 1280x768 with FSR 1 at 50 and once at the screen's size (**Drawn at**), at each screen size,
with `OPENDMT3_PASS_TIMES=on` and the card's clocks read beside it (`gpu/clocks.py`). Other programs were using the
card, and its shader clock moved between 225 and 2535 MHz within a run, so each line of medians (over its 2 s) is
taken at its own clock, as thousands of the card's cycles (microseconds times MHz over 1000), and the table gives the
medians of the 16 or 17 lines of each run. The game's step runs from the frame's start to the chain's first
timestamp, so it holds the gaps where the card waited for the CPU too: it bounds the game's drawing from above.

| Screen | At 1280x768 with FSR 1: the game, the chain and layer, both | At the screen's size: the game, the chain and layer, both |
|---|---|---|
| 1920x1080 (drawn at 1800x1080) | 108, 145, 247 | 81, 36, 117 |
| 2560x1440 (drawn at 2400x1440) | 71, 191, 262 | 124, 50, 175 |
| 3840x2160 (drawn at 3600x2160) | 81, 382, 481 | 328, 96, 423 |

The chain drawn at the screen's size is the bars, a one-to-one copy and the layer. The game's drawing grew most at
3600x2160, nearly eight times the pixels of 1280x768, by about what FSR 1's passes cost there; at the card's boost
clock the whole frame there is about 0.17 ms. Each screen's frame, dumped by the chain, was held against the same
screen drawn at 1280x768 (the title, the mode select, the tutorial, the song select with its preview, a song with its
video and notes, the result, the end) at 1920x1080, the title, the mode select, the song select and a song at
2560x1440 and the title, the mode select and two moments of a song at 3840x2160: every part in its place and at its
size, and the click on TOUCH to START reached the game's button.

#### Supersampling, textures, bars and color

On 2026-12-03 and 04, the same card, a whole song of 123 seconds as a guest on the GPU image (`gpu/song.sh` with no presses,
`OPENDMT3_PASS_TIMES=on`, the safety net off so that each run keeps its choice), once for every choice at each screen
size, the game drawn at the screen's size (**Drawn at**): the release before, this one with nothing chosen, SSAA 2x,
SSAA 4x, and **Textures**, **Bars** and the four sliders of **Color** together. Thousands of the card's cycles a frame,
each two-second line at its own clock (`gpu/clocks.py`; most at 2535 or 2760 MHz) and the medians of a song's 59 or 60
lines: the game, the chain and layer, both. The game's step holds the gaps where the card waited for the CPU, as above:
at 1920x1080 it is mostly those (260 and 407 for the same drawing), so what supersampling adds to it shows at the larger
sizes.

| Screen | Before | Nothing chosen | SSAA 2x | SSAA 4x | Textures, bars, color |
|---|---|---|---|---|---|
| 1920x1080 (the picture 1800x1080) | 407, 91, 498 | 260, 90, 347 | 200, 195, 393 | 522, 221, 742 | 410, 121, 531 |
| 2560x1440 (2400x1440) | 432, 99, 531 | 437, 102, 537 | 523, 263, 785 | 664, 308, 972 | 435, 138, 570 |
| 3840x2160 (3600x2160) | 537, 136, 673 | 498, 132, 631 | 683, 457, 1141 | 1020, 548, 1569 | 543, 175, 718 |

At its own 1280x768 with FSR 1 at 1920x1080 the game came to 384, 212, 596 before and 387, 215, 602 after. The heaviest
choice, four pixels for each of 3600x2160 (7200x4320), is 0.57 ms a frame at the card's boost clock, with a sixtieth of a second to
spend. Pass by pass at that clock:

- **Bringing the picture down** takes 35, 54 and 114 microseconds at the three sizes with SSAA 2x, and 45, 73 and 145 with
  4x.
- **The blurred bars** take 22 to 28 microseconds, their picture's blur included, against 11 to 13 for the dark ones.
- **The color** is put on by the copy to the window, which took 11, 14 and 26 microseconds with it and without it.
- **The larger textures** are made after the frame's picture, in the frames that first draw with one: 30 to 54
  microseconds there by the median of those lines, 1.1 ms by the longest. They took up to 256 MB of the card's memory in
  the song select, which is their room, and 55 MB in the song, where five draws in six read one.

The game's address space had the same left at its least in every run of a size, with the choices and without: 2995, 2989
and 2975 MB of its 4 GB.

How long a frame takes is decided by the rest of the test there: Wine reads every picture back from the card to the
virtual screen (9.3 ms at 3840x2160 by itself, above), and the PC had a load average of 15 to 40 from other work while the
songs ran, at 54 to 60 frames a second at 1920x1080, 40 to 57 at 2560x1440 and 29 to 35 at 3840x2160, which moved with that
load from one run to the next more than with the choice. So the tutorial was played twice more in ways where that work
falls on all alike:

- **Three games at once** at 1920x1080 for two minutes, twice: the release before, this one with nothing chosen and this
  one with the larger textures. Each held 16.7 ms a frame, and a frame's work on the processor came to 4.40, 4.59 and
  4.60 ms the first time, 3.86, 3.84 and 4.21 ms the second.
- **One game with the choices in turns**, seven seconds each, six times over (`choice.now`, `tone.now` and `textures.now`
  in the measuring folder), under a load average of 12 to 14: the frame's length and the length 99 % were within, the
  medians of the two-second lines in ms. Under twice that load the same turns came to 16.7 to 16.9, 18.9 to 21.0 and 28.5
  to 29.7 ms a frame at the three sizes.

| Screen | Nothing chosen | SSAA 2x | SSAA 4x | Textures, bars, color |
|---|---|---|---|---|
| 1920x1080 | 16.7, 17.0 | 16.7, 19.0 | 16.7, 17.0 | 16.7, 17.0 |
| 2560x1440 | 16.7, 17.0 | 16.7, 17.0 | 16.7, 17.5 | 16.7, 17.5 |
| 3840x2160 | 21.4, 28.9 | 22.6, 30.5 | 21.8, 28.5 | 18.1, 25.8 |

The chain's dumps of each choice were looked at side by side, whole and at four times their size: supersampling on the
title, the mode select, the tutorial, the song select and a song, the larger textures on the title, the tutorial, the
song select, a song and its result. With SSAA the edges of turned and slanted parts and thin lines are even, and the
art that stands still looks as it did; with the larger textures words, the notes' rings and the panels' edges are
finer, a little at 1920x1080 and plainly at 3840x2160.

#### Anime4K

The shader passes (`third_party/anime4k/generate.py`, from Anime4K's own mpv shader of its CNN x2 S) were held against
a reference that runs that shader's maths in 32-bit floats, on the game's title frame from the chain's dump at
1920x1080: 63.7 dB PSNR, no pixel more than 2 levels of 255 apart (the passes keep their features in half floats).

Its picture against the other filters: seven of the game's own frames (the title, the mode select, the tutorial, the
song select, two moments of a song, the result), each made smaller by a window's scale with an area filter, enlarged
back to 1280x768 by each filter (FSR 1 and NIS by references of the chain's passes, at sharpness 50), and held
against the frame itself: PSNR, SSIM, and the share of pixels pushed more than 16 levels of 255 past the range of
their 3x3 neighbours in the frame itself (rings the frame does not have). The means of the seven:

| Filter | At 1920x1080's scale (1.41): PSNR, SSIM, rings | At 3840x2160's scale (2.81): PSNR, SSIM, rings |
|---|---|---|
| Smooth | 31.87 dB, 0.9800, 0.000 % | 27.00 dB, 0.9280, 0.806 % |
| AMD FSR 1 | 32.90 dB, 0.9847, 0.002 % | 27.84 dB, 0.9417, 0.454 % |
| NVIDIA NIS | 30.75 dB, 0.9752, 1.308 % | 27.05 dB, 0.9364, 2.300 % |
| Anime4K | 33.55 dB, 0.9868, 0.099 % | 28.27 dB, 0.9492, 0.414 % |

Anime4K came out ahead of FSR 1 on each of the seven frames at both scales, in PSNR and in SSIM. Anime4K's larger
models came closer still, by 0.1 to 0.2 dB (M, about twice the work) and 0.35 to 0.55 dB (VL, about eight times), and
were left out.

Its GPU time on the card, the filters in turns on the title screen in one run of the game (`choice.now`, 10 s each,
three rounds; the card's clock moved between 225 and 2535 MHz, so in thousands of the card's cycles, each line at its
own clock, the medians of the lines):

| Filter | 1920x1080: its passes, the chain and layer | 3840x2160: its passes, the chain and layer |
|---|---|---|
| Smooth | bilinear 20; 45 | bilinear 63; 92 |
| AMD FSR 1 at 50 | EASU's lengths 20, EASU 69, RCAS 27; 145 | EASU's lengths 20, EASU 257, RCAS 80; 450 |
| NVIDIA NIS at 50 | edges 17, column sums 23, scaler 64; 133 | edges 18, column sums 45, scaler 244; 348 |
| Anime4K | network 121, its 2x picture 35, to the window 22; 253 | network 122, its 2x picture 35, to the window 63; 263 |

Its four layers run on the game's 1280x768 pixels whatever the window's size, so its cost hardly grows with the
window, where EASU's and NIS's scaler grow with the window's pixels: about 1.7 times FSR 1's chain at 1920x1080, 0.6
times at 3840x2160. At the card's resting 225 MHz its chain takes about 1.1 ms of a 16.7 ms frame at 1920x1080 and
1.2 ms at 3840x2160.

#### The background videos decoded ahead

On 2026-12-04, the same card, the guest's tutorial at 3840x2160 and 240 Hz with the launcher's default picture
(`gpu/holds.sh` with `OPENDMT3_REFRESH=240`, `OPENDMT3_VBLANK=wait` and `OPENDMT3_PRESENT_EVERY=0`, which leaves out the
copy to the virtual screen a player's PC does not make), each frame's time by what it went on (`OPENDMT3_FRAME_PARTS`).
Four runs of one build in turns, the videos decoded ahead and on the game's frame (`OPENDMT3_VIDEO=game`), about 19,000
frames each. Other work took a part of the PC's 32 processors throughout, more in the last run.

| Run, the load average over it | Frames a second | Over a refresh late | The game's own work, median and 99 % | Frames whose game's work alone was over 4.17 ms |
|---|---|---|---|---|
| Ahead, 14 to 9 | 237.0 | 1.2 % | 0.66, 2.03 ms | 1 |
| On the game's frame, 9 to 7 | 230.1 | 4.9 % | 0.62, 4.35 ms | 241 |
| On the game's frame, 7 to 8 | 224.9 | 7.0 % | 0.77, 4.89 ms | 368 |
| Ahead, 8 to 17 | 208.6 | 12.6 % | 1.02, 2.76 ms | 21 |

On the game's frame 2,400 of a run's frames had a picture to decode, 1.2 ms in the middle and over 4 for the slowest; ahead
no such frame is left, and what makes a frame late is the PC's other work. A frame took 1.7 ms of its 4.17 in the first run:
0.76 ms the game, 0.38 openDMT3's picture chain on the processor, 0.60 waiting for the card.

On 2026-12-05 the same run with the PC almost to itself (a load average of 2 to 7, the videos ahead): 239.8 frames a
second over 20,109 frames, 20 of them late (0.10 %), 99 % of the frames within 5.20 ms, the longest 12.3 ms. The
judgement line moved 2.95 pixels a frame of the 3840 in the middle and stood still in no frame.

The pictures are the client's own (`tests/e2e/windows/videos.sh`, with the game's Bink): 21 videos, 8,000 pictures, every
plane the same to the byte.

#### A song, each frame started just in time, before and after

On 2026-11-13, the same card, a whole song as a guest on the GPU image (`gpu/song.sh`: PulseAudio's null sink, so the
music lock holds the song at 60 a second), the layer at a player's defaults, 80 presses a run from the song's 20th
second, each timed by the layer from its message to its frame done on the GPU (the 76 to 79 inside the song counted).
One run at a time, in the order below: before (this release's build), after, and after with `OPENDMT3_JIT=off` (every
frame started at once: the two differ in nothing else). "Read to done" is the part from the game's read of a press to
its frame done, the press's own wait for that read falling anywhere in a frame either way; "just in time" is the share
of the song's frames started so; the load is the 1-minute load average at the run's start, the PC being shared with
other work.

| Screen, build | Just in time | Frames a second | Spread, 99 % (ms) | Over 20 ms | Music at the stop (ms) | Press to done: median (10 %, 90 %) (ms) | Read to done (ms) | Load |
|---|---|---|---|---|---|---|---|---|
| 1280x768, before | - | 59.98 | 2.85, 29.6 | 2.9 % | +47 | 23.8 (15.7, 30.9) | - | 21 |
| 1280x768, after | 65 % | 59.99 | 2.21, 26.6 | 2.1 % | +13 | 21.0 (14.5, 28.9) | 14.1 | 10 |
| 1920x1080, after, off | off | 60.00 | 2.95, 32.3 | 4.0 % | -3 | 23.1 (16.0, 31.0) | 15.1 | 6 |
| 1920x1080, before | - | 60.00 | 2.65, 30.2 | 2.4 % | -10 | 23.1 (16.9, 31.0) | - | 9 |
| 1920x1080, after | 0.3 % | 59.99 | 4.12, 34.1 | 7.6 % | -3 | 24.2 (13.3, 33.1) | 15.4 | 11 |
| 1280x768, after, off | off | 60.00 | 2.31, 28.9 | 2.0 % | -10 | 23.0 (17.4, 31.0) | 15.4 | 12 |
| 1280x768, after | 86 % | 60.00 | 1.87, 22.2 | 1.1 % | -3 | 21.7 (15.4, 29.0) | 13.6 | 12 |
| 1920x1080, after, off | off | 60.00 | 1.52, 21.5 | 1.2 % | -3 | 20.7 (16.9, 31.4) | 15.5 | 5 |
| 1280x768, after, off | off | 60.00 | 1.39, 21.3 | 1.1 % | -13 | 22.6 (16.8, 30.5) | 15.8 | 3 |

At 1280x768 Wine's present, with each frame read back from the card to the virtual screen, leaves room before the
next tick on most frames: over the two pairs (`song.py compare`), the frames started just in time took 1.7 ms off from
the read to done (13.86 against 15.60 ms at the median over 155 and 156 presses; 1.2 to 2.1 at 95 %, by resampling)
with the same pacing.
At 1920x1080 the present takes about 9 ms and leaves less than a frame's work and spare: the frames start at once, and
from the read to done is the same. The frames' spread follows the machine's load more than the build. Two runs before
these at 1920x1080, before and after, under a load of 12 and 18, fell to 57.2 and 56.1 frames a second (15 and 29 %
over 20 ms) and are left out.

#### A song after stalls on a 60 Hz display, before and after

On 2026-11-13, the same card and `gpu/song.sh` at 1280x768 with no presses, the layer at a player's defaults. Two
measuring switches make Wine's virtual screen a 60 Hz display with VSync: `OPENDMT3_REFRESH=60` gives it the rate,
and `OPENDMT3_VBLANK=wait` brings each present back at its next refresh, read from the raster position, which Wine
keeps on a 60 Hz clock. `OPENDMT3_STALL=100,400` stalls each play of the music 100 ms at 20 s and 400 ms at 40 s. Three
runs one after the other: the release's build; a build of the same change before the next frame's GPU time was
counted in its estimate; that build with `OPENDMT3_CATCHUP=off` (the lock as before). "Music at the stop" is the
music played less the frames counted at 60 a second, for the song and for the tutorial before it.

| Run | Music at the stop (ms): song, tutorial | After the stalls (the tutorial's) | Frames left unshown in the song | Presents a second, over 20 ms | Load |
|---|---|---|---|---|---|
| Caught up, the release's build | -3.3, -16.0 | 100 ms: 7 frames left unshown over 4.20 s (42 shown after all); 400 ms: 23 over 2.30 s; none too late | 15 | 58.0, 14.9 % | 6 |
| Caught up, before the GPU's part | +14.7, +1.3 | 100 ms: 5 over 0.58 s; 400 ms: 24 over 2.65 s; none too late | 157 | 58.7, 3.7 % | 7 |
| As before | +1984.7, +1132.3 | - | none | 59.1, 5.7 % | 4 |

As before, the frames ended far more than the stalls' 500 ms behind. On a display that shows a frame a refresh, a
present that misses its refresh shows a refresh late, and so does every frame after it: 4 to 8 % of them missed here,
where the virtual screen's read back and the machine's load make presents late. The lock's steps off the ticks never
reached the screen. Caught up, each was won back by a frame left unshown a few frames later. The release's build
counts the chain's GPU time, read from its timestamps, in the next frame's estimate. Under WSL's D3D12 those
readings run long now and then, so the next frame was judged not ready more often: 251 frames planned in the
tutorial were shown after all, and its 100 ms took 4.2 s to win back. In that run's song the music's own cursor
twice stood still, for 1.7 and 1.9 s. The lock held the frames back for it (48 frames a second for some seconds: the
14.9 % over 20 ms), and both stalls fell into those stretches, so it needed only 15 frames left unshown.

On 2026-11-19, the same card, `gpu/sizes.sh` with 0.4.0's build (the two heavy starts on 0.4.0 with
`OPENDMT3_MEMORY_WATCH`), each size at its Windows scaling, the game's title and its tutorial as a guest. In the first
pass other jobs ran on the machine (the others' load 6 to 22 against the quiet machine's 5), so its pacing was said, not
judged, and at 3840x2160 the virtual screen's read back alone took the test 20.3 ms a frame then, more than a frame at
60 (52.8 to 58.2 frames a second in full screen, 60.0 in a window of 2700x1620). The second pass, on a quiet machine
(the others' load 1 to 4), took 14.3 ms for it: 3840x2160 at 150 % and at 200 % and 2560x1600 at 150 % held 60 at
every upscale filter on the title and at the defaults in the tutorial, and the heaviest choices at 3840x2160 (SMAA
Ultra drawn at the screen's size with the flip model at 200 %, Anime4K at 100 %) ran at 60.0.
The chain's GPU time a frame on the title (the card at its idle clock, 225 MHz), the layer's own pass with nothing,
the bar and the menu shown, the median rise of the words' edges, and the parts' textures made when the picture changes
size:

| Size | Scaling | The test's own present | FSR 1 | NIS | Anime4K | SMAA Ultra drawn at the screen's size | The layer's pass | Words' edges | Textures at a size |
|---|---|---|---|---|---|---|---|---|---|
| 1920x1080 | 100 % | 3.3 ms | 0.53 ms | 0.54 ms | 0.88 ms | 0.43 ms | 36, 44, 46 us | 1.0 to 1.3 px | 10 to 15 ms |
| 2560x1440 | 125 % | 10.7 ms | 0.81 ms | 0.77 ms | 0.92 ms | 0.61 ms | 36, 49, 52 us | 1.1 to 1.5 px | 6 to 18 ms |
| 3440x1440 | 100 % | 8.1 ms | 0.87 ms | 0.78 ms | 0.86 ms | 0.62 ms | 36, 39, 50 us | 1.1 to 1.5 px | 8 to 16 ms |
| 2560x1600 | 150 % | 7.7 ms | 0.90 ms | 0.89 ms | 0.79 ms | 0.65 ms | 35, 50, 53 us | 0.8 to 1.6 px | 7 to 15 ms |
| 3840x2160 | 150 % | 20.3 ms | 1.59 ms | 1.37 ms | 0.97 ms | 1.06 ms | 36, 57, 73 us | 1.3 to 1.6 px | 12 to 34 ms |

- **The layer at each size**: attached at the screen's size and scaling (the dart 32, 40 and 48 pixels at 100, 125
  and 150 %), every act answered at its place (the bar from a rest at the top edge, the menu, its SOUND row, the
  question and Keep playing, a toast, a window and back, its two sizes, minimise and back, in the tutorial the
  question with its line, the 3, 2, 1 and Quit the game, ended 1.2 to 2.3 s after). Its measures follow the picture's
  height (2.81 output pixels a game pixel at 3840x2160), so they are as large on a 27-inch 3840x2160 screen as on
  a 27-inch 2560x1440 one (the buttons' capitals 4.0 mm) and larger than Windows' own 9 point text there (2.0 and
  2.5 mm). Its words are drawn at the screen's pixels at every size: their edges rise over 1.3 to 1.6 pixels at
  3840x2160, where words enlarged from the game's size would rise over about 2.8.
- **The pointer**: every press the game read in the tutorial at 2560x1440, 3440x1440, 2560x1600 and 3840x2160 (the
  picture's left edge, its bottom corners, its middle, TOUCH to START, each bar), and TOUCH to START at 1920x1080, went
  to the game pixel under it (0,767 and 1279,767 at the corners), a press
  on a bar past the game's edge on its side (-22 left, 1301 right at 3840x2160; -8 over and 776 under at 2560x1600).
  In a window smaller than the game's picture (960x576) the display fix's whole-number sums reach no client point for
  some game pixels, and the read was the one next to it (592 for 591).
- **A small window at 125 % and over**: 0.4.0 kept the layer's unit at 0.75 in screen pixels whatever the scaling, so
  in a window of 960x576 its buttons were 38 x 26 pixels under a dart of 40, 48 and 64 at 125, 150 and 200 %. The
  smallest unit now grows with the scaling as the dart does: 56 x 38 at 150 %, 75 x 51 at 200 %.
- **The 32-bit process at 3840x2160** (large-address aware: 4095 MB of addresses): 3588 MB free at the start; at the
  least 3008 MB free with SMAA Ultra drawn at the screen's size and the flip model at 200 % (1054 MB committed at the
  most), 2977 MB with Anime4K (1086 MB), the largest free block 2048 MB throughout. The card's memory in use: 480 MB
  more than with no game for the first, 360 MB for the second; 200 MB at 2560x1440.
- **Resets at 3840x2160**: five switches to a window and back drawn at the screen's size, and with the flip model's
  own reset at every change of the window's size, each followed by frames at once; the parts' textures made again in
  4 to 34 ms each time (none while the game plays). A device lost by the chain's measuring reset did not come back
  ([architecture.md](architecture.md)): the game's own resets all failed, held by a texture of its own.

#### The chart across a hold, before and after

On 2026-11-19, `gpu/holds.sh` at 1280x768 with no presses and `OPENDMT3_STALL=200`, the layer at a player's defaults
with the score watched (`OPENDMT3_LINE_WATCH`), on the sound image of `song.sh` (PulseAudio's null sink, real time):
the guest's tutorial, then a song, each held still under the question for 5 s at 32 s and 50 s into its music (8.0 to
8.4 s in all with the 3, 2, 1), the song also minimised for 5 s at 68 s and brought back by the taskbar's restore
(7.8 s), and the layer's own stall of 200 ms 20 s into each music. 0.4.0's layer was measured with the watch added
and nothing else changed, by the same steps before they were this script (its tutorial on the GPU image, its song on
the CPU's); 0.4.1's by the script, on the CPU's. "Score" is the score player's time across a hold, its ticks times
one tick's length (a tick was 2.54 and 2.65 ms here), "music" the music's move across it, and "moved" how far the
score went ahead of the music over the hold, from the means of the music's position less the score's time over 2 s
on each side (the music's cursor moves in 10 ms steps).

| Hold | 0.4.0: score, music, moved | 0.4.1: score, music, moved |
|---|---|---|
| Tutorial, question at 32 s | +8442.8, +30.0, +8420.7 ms | +7.9, +30.0, -13.6 ms |
| Tutorial, question at 50 s | +8339.5, +20.1, +8314.1 ms | +15.9, +20.0, -0.2 ms |
| Song, question at 32 s | +8257.1, +20.0, +8236.5 ms | +17.8, +20.0, -3.6 ms |
| Song, question at 50 s | +8234.2, +30.0, +8215.7 ms | +12.7, +20.0, -0.9 ms |
| Song, minimised at 68 s | +7771.8, +20.0, +7766.8 ms | +2.5, +20.0, -2.9 ms |

With 0.4.0 the score counted each hold's whole length at the next frame: after the tutorial's two holds its chart
was 16.7 s ahead of its music and the tutorial's music stopped at 63.1 s of its 79.8; the song's music stopped at
99.0 s of its 123.2. With 0.4.1 the score counted only the time between its two frames that was not held (2.5 to
17.8 ms, where 11.6 to 23.0 ms were not held), and both musics played to their end (79.9 and 123.2 s). The largest
move, -13.6 ms at the tutorial's first hold, is the clock's own step: a hold is measured on the interrupt time the
score reads, which Wine moves in steps of its own, and the score counted 7.9 ms there where 17.8 ms were not held.
The stall of 200 ms moved neither (the score against the music -0.8 and +0.9 ms across it), and the score's place
of the line, its row and its sixteenth matched the game's own fields in every one of the 12,526 frames the score
counted. `ingame.sh` judges each hold of its own play by the clocks alone: the score counts only the time between
its two frames that was not held, within a tick and 20 ms (its sound is ALSA's null device, whose clock runs fast:
there the music's position moved 8.5 s across a minimised hold of 3.75 s). Its play on 0.4.0's layer with the watch
failed there, the score having counted 9.9 and 3.8 s across the question's hold and the minimised one; on 0.4.1's it
passed, the score counting 15.9 and 21.2 ms.

#### The audio offset's judging, measured

On 2026-11-19, `gpu/judge.sh` on the CPU image (its two runs, 13 minutes): the song after the guest's tutorial, its
216 plain notes pressed by the layer 80 ms after their time and on it in turn. The tutorial plays itself: its judge
judged its notes on its own, its own-play flag set at every press there and at none in the song.

| Audio offset | Pressed | Judged at (median, from and to) | The game's levels |
|---|---|---|---|
| 80 ms | 80 ms after its note | +7.6 ms (+0.0 to +17.8) | 6 for all 108 |
| 80 ms | on its note | -71.1 ms (-78.8 to -61.0) | 5 for all 108 |
| None | on its note | +5.1 ms (+0.0 to +17.8) | 6 for all 108 |
| None | 80 ms after its note | +86.4 ms (+78.8 to +96.5) | 5 for 47, 4 for 61 |

A press is made at the first frame its time is reached, so each was judged up to a frame (16.7 ms) after the time
asked. With the offset, the count the line and the notes are drawn by was 80 ms behind the score's own in every one of
the 12,178 frames counted past each score's first 3 s (1.24 ms off it at most, within half a tick); with none, the
score's own in all 12,170.

## Before a release

1. `./dmt3 test` (the unit tests, the boundary test, pyflakes), `native/cardreader/test.sh`, then the launcher's and
   the site's screens.
2. The release's build: `OPENDMT3_SIGNING_KEY=<the key's file> packaging/release.sh vX.Y.Z OUT_DIR` (the version
   check, the build with the update packages signed, its `licenses/` gathered; CONTRIBUTING.md), or
   `./dmt3 build OUT_DIR` for a build alone, whose packages are signed only when the key is named the same way. The
   two update tests need no key.
3. The Wine tests with that build, `setup_over.sh` with the last release as the older launcher.
4. `tests/e2e/upgrade/run.sh` with the last release's tag, and the load test.
5. On a real Windows PC: the installer to a song, at the PC's own scaling.
