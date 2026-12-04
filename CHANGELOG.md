# Changelog

What changed in each release of openDMT3. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/): a release with a new feature raises the minor number,
one of fixes, changes and smaller additions raises the patch number. Each release's section here is its release notes.

## [Unreleased]

## [0.8.1] - 2026-12-05

The game keeps up with a 4K display at 240 Hz, its chart stays with its music, and the launcher no longer flickers. Every
screen has more room: no edge runs right beside another.

### Changed

- The game's background videos are decoded ahead of time on other processor cores, not within the frame that shows them.
  At 240 Hz such a frame often came late, whatever the graphics card. The pictures are the same, to the byte. With the
  default picture at 3840x2160 and 240 Hz, the tutorial on a GeForce RTX 4090 ran at 239.8 frames a second, one frame in a
  thousand late.
- In a song, the judgement line and the notes move the same distance at every frame of a fast display. They moved by the
  game's whole ticks, one at a frame and two at the next.
- The chart stays with its music through the whole song. A sound device's clock is never quite the PC's, and a moment in
  which the sound stopped left the notes ahead of their music until the song ended. Now the chart follows the music, too
  slowly to notice, and after a longer stop the music goes on where the chart is. This is with **Frame pacing** at
  **Locked to the music**, the default.
- With VSync on at more than 60 Hz, frames are no longer sent ahead of the display after a late one, where they waited up
  to three refreshes to be seen.
- The launcher's pages change in one go. The page you had stays until the new one is complete, then fades into it. So do
  the settings and the first-start guide, and the launcher, its lists and its dialogs appear only once they are drawn. With
  Windows' animation effects off there is no fade.
- The launcher says **Saved** for long enough to be read, and nothing moves when it does.
- The launcher, the installer, the in-game menu and the sites have their room evened out. Borders, lines and buttons that ran
  a few pixels from each other are now one edge or stand clear, and what a card holds starts and ends on the same lines. The
  in-game **Sound** panel is wider and taller, with room around the chosen slider.
- The button, field or switch the keyboard is on shows it by its own edge, not by a second line around it.

### Fixed

- With **OpenAL Soft** or **Exclusive** as the **Mixer**, high tones were lost on a 48 kHz sound device: 4 dB at 14 kHz,
  10 dB at 16 kHz. They are kept up to 18 kHz now.
- Moving the installer's window by its top while it installed ended it. It moves like any window now.
- On the admin site, the message with a new account's password, shown only once, was above the part of the page you came
  back to. You see it at once now.

## [0.8.0] - 2026-12-04

The game's online modes play on your server: CREW RACE against other crews' best sessions, and CREW CHALLENGE with its
missions. What the result screen shows is kept and shown, CLUB's DJ sets with it. The game shows the player's crew and
plays with the note skin they chose. The picture can be drawn finer than the screen, with the game's own pictures
enlarged, its colors set and its bars filled.

### Added

- **CREW RACE**: the other crews of your server, each raced by its best member's best POP session of three stages, and
  the members of your own crew. Nobody sets anything up; the sessions played before this version count. While a server
  has few crews, those your client data brings for the mode are there to race. A crew's page shows its course and its
  races.
- **CREW CHALLENGE**: seven sets of missions made from your song list, from easy to hard, three special missions that
  are new every Monday, and three crew missions a week that several members clear together, each worth 10 per cent
  more MAX points for the whole crew until Monday. **CREW**, **Missions** on the site shows them all with your best of
  each.
- On the admin site, **Crews**, **Missions**: show or hide any set, and make your own, for good or for some days,
  mission by mission or as a copy of another. The API has the same calls.
- CLUB's results: a cleared DJ set is kept as one play, with its stages in the order they were played. The sets have
  their list, with their pictures and titles, beside the songs (**Songs**, **CLUB sets**), boards of their own, and
  CLUB its tab in the rankings. A set's experience, MAX points and crew points count as the game counts them.
- Each play's rank (S++ to C), trophy (gold, silver, bronze, ALL COMBO, PERFECT PLAY), max combo and judgements: on
  Home, a DJ's page, a song's boards, the plays log with its CSV file, the API, and the launcher's **Play** and
  **Records** pages.
- In the game, the song select shows your max combo and the trophy of each chart beside MY RECORD.
- Your crew in the game: its name and emblem on the song select and beside the notes, and its points on the result
  screen, as the game counts them.
- The note skins: the notes and the light of a hit in one of the game's thirteen looks, chosen with the DJ card (**My
  account**, the admin's page of a player, the API).
- **SSAA 2x** and **SSAA 4x** in **Anti-aliasing**: the game draws two or four times as many pixels as the screen has,
  and openDMT3 brings them down to it, so what turns, slants and scales has even edges. Choosing one sets **Drawn at**
  to **Screen size**. It steps down by itself when the graphics card cannot keep up.
- **Textures**, with the game drawn at the screen's size: your graphics card redraws the game's own pictures (notes,
  words, panels) at twice their size as they are first drawn, with Anime4K's network. Words, rings and the edges of
  panels come out finer, the more so on a 1440p or 4K screen. Nothing is downloaded or written.
- **Bars**: beside a picture that keeps its shape, the game's own picture, enlarged, blurred and dark, in place of
  plain dark bars. It follows the game slowly, so nothing flashes at the edge of your eye.
- **Color**: **Brightness**, **Contrast**, **Saturation** and **Gamma** for the game's picture, each a slider with the
  game's own picture in the middle. The overlay keeps its own colors.
- `openDMT3.exe --set` takes them all: `antialiasing=ssaa-2x|ssaa-4x`, `textures`, `bars`, `brightness`, `contrast`,
  `saturation`, `gamma`.

### Changed

- A play's score is the one the result screen shows, with the FEVER BONUS and the MAX COMBO BONUS, which were left
  out. The plays kept so far are brought up to it at the first start, with their rank, trophy and combo, from the
  bytes kept beside them. Every best and every ranking is then of the same scores.
- A DJ's level counts each stage by its pattern and rank, as the game's own table has it. Before, every stage counted
  as an A and by its chart's level, so levels may change at the first start.
- The song list holds the CLUB sets, the note skins, every rank's experience, and what the crew modes need: the speeds
  of POP's charts, the pictures of the mission sets and the crews to race. The launcher reads it again by itself at
  the next start; on a server, read the client data once more (**Song list**, or `./dmt3 catalog`): until then sets
  show by their numbers, levels count by an A, and there are no note skins to choose and no missions. A song list
  saved by this version needs a server of this version.
- Crew points are the game's own count for a player it knows to be in a crew. The server counts by the game's table
  only for one who joined a crew after the card login.

### Fixed

- The MAX points a session earned are kept, as its plays were, while the database server is away for a moment.
- Drawn at the screen's size, the game no longer shows thin light or dark lines where two parts of a panel meet, or
  along the edges of its pictures.
- The picture steps down by itself on a graphics card too slow for the game alone too, when the picture's own work is
  much of each frame. Before, no frame was counted there, and very slow ones took a minute and a half to count.
- A result is kept once when the connection to the database server goes between its commit and its answer. Before, its
  stages were there twice.
- A score no stage can have is refused, as a song the game does not have was.
- A value of the launcher's settings file it cannot take (edited by hand, or a newer launcher's) has its default. Before,
  every choice of the Screen, Sound and Controls pages went back with it.
- A new crew or account never gets the number of one that is gone, whose lines in the change log came with it, on
  SQLite and on a database server the data was copied to.
- Crew points the server counts for a session whose results waited for the database are of the week it was played in.
- The Helm chart gives an upgrade of a very long history up to half an hour. Before, Kubernetes stopped the server
  after two minutes and began again.

## [0.7.1] - 2026-12-03

The server's Docker image, which 0.7.0 did not have: a server on Docker or Kubernetes goes from 0.6.0 to this one.

### Fixed

- The server's image is on ghcr.io again (`ghcr.io/kanggu12/opendmt3-server:0.7.1`): 0.7.0's was never put there, as a
  test failed on its way, so `./dmt3 up` and the chart of 0.7.0 found nothing to download.
- With the services apart, the site service shows a new point of the day's charts also when it was written within the
  same tick of the file system's clock as the one before.

### Changed

- The README says what the game's modes do not keep yet: CLUB's results, the crew in the game, crew races and missions.

## [0.7.0] - 2026-12-03

The server's parts apart: the cabinets' game, the players' site and the admin pages each in a process, a container or a
pod of its own on one database server, moved there and back with one command; and a cache they can share, Redis or
Valkey. One process stays the default, and the simple way.

### Added

- The server's services apart, on a database server: `--role game`, `site` or `admin` (or `OPENDMT3_ROLE`), each a
  process, a container or a pod of its own with its own listener and operations port, one data folder for the three;
  `compose.split.yaml` with a PostgreSQL or a MariaDB beside it, and the chart's `layout: split` (the Server tab's
  cluster commands then name its three Deployments). They meet in the database (each service's presence, the count of
  changes the lists are kept by, the launchers heard), never call one another, and start together on an empty
  database; the admin service's **Network** tile shows each with its lamp, out at once when that service stops, and
  the Grafana dashboard each service's processes ([The services apart](docs/server.md#the-services-apart)).
- `./dmt3 layout split` moves a server run by Docker Compose apart a step at a time: a PostgreSQL beside it (or
  MariaDB, or a database server of yours), its data moved by the server's own switch (`--switch-only`), the three
  started and waited for; a step that fails, Ctrl-C or a closed terminal says why and leaves the server running.
  `./dmt3 layout one` goes back on the same database, `./dmt3 layout` says how it runs, and every `./dmt3` command
  follows the layout, the data's also after `./dmt3 down`. The admin's Server tab says the layout on its Network tile
  and gives the command to the other under its Details (`GET /api/v1/server/services`).
- A cache the server's services share: Redis 6.2 or later, or Valkey 7.2 or later, at one address; none by default. The
  admin's **Server** tab sets one from the Data tile's Details a step at a time (what to use, its address and its
  account, then a check that must pass: it answers, signs in, is a release openDMT3 takes, writes, reads and deletes its
  keys, passes events on; a user without the rights gets the ACL command its admin runs) and says whether it answers;
  `OPENDMT3_CACHE` is the deployment's way, `GET /api/v1/server/cache` and `POST /api/v1/server/cache/test` the API's.
- What the cache is for, said as measured: apart, the site's lists made from everyone's plays go through it, so a site
  started again reads them instead of making them again; one process keeps its own, and with one process a service none
  is the fastest. The Server tab, `./dmt3 cache` and [the guide](docs/server.md#a-cache) say when a cache pays. One that
  is away, slow or restarted never stops the server: every read is made from the database meanwhile, the tile says so,
  and `opendmt3_cache_up` with the dashboard's cache panels shows it.
- With Docker Compose, `./dmt3 cache on` puts a Valkey beside the server with either layout (its password made and kept
  in `.env`, the server's own checks passed before it is kept; a step that does not pass leaves the server as it was),
  `./dmt3 cache` says how it answers, `./dmt3 cache off` takes it away, and the Server tab gives the command. On
  Kubernetes the chart runs a Valkey of its own beside the server (`cache.valkey.enabled`, its password the chart's or a
  Secret of yours) or names yours. The image and the packages carry the cache's driver (redis-py 8.1.0).
- On the server's command line, in the terminal's language: `--count-accounts`, `--switch-only` and `--cache-check`.

### Fixed

- On Windows, a change made on the admin pages (the notice, maintenance, a setting, a picture) no longer fails when the
  server reads that file at the same moment: the system refuses to replace a file being read, and the write now waits
  that moment out.
- A server started first on an empty database named by mistake starts on the right one, empty too, once the settings
  name it; it was refused as if the players were in the first.
- A ban, a new password and a change of MAX points are each kept whole with their line in the change log, or not at all.
- `./dmt3` reads `.env` as Docker Compose does (double quotes with their escapes, a variable's name, a comment after a
  value, `export`), and a line whose value a command does not change stays as you wrote it.
- On PostgreSQL, a backup made by a command while a restore runs holds every play of its moment.
- `./dmt3 remove` with `COMPOSE_PROJECT_NAME` in `.env` names this server's volumes; it named those of a server of the
  usual name. `./dmt3 expose --off` takes Caddy away and no other container of the project.

## [0.6.0] - 2026-12-03

The server's data on a database server, PostgreSQL, MySQL or MariaDB, beside its own SQLite file and moved there from
the admin pages; the server's settings as four tiles, each change a step at a time; health, metrics and trusted
authorities for running it among other services; and signing in through OpenID Connect providers and LDAP
directories, on the sites, the admin pages and the launcher.

### Added

- A database server for the server's data, beside the data folder's SQLite file, which stays the default: PostgreSQL
  13 or newer, MySQL 8.0.23 or newer, or MariaDB 10.6 or newer. The admin's **Server** tab moves the data there a step
  at a time: the kind; where it is (its address, the database and the account; the encryption and a whole address
  folded); its checks, which run by themselves (the server reached, the encryption, the sign-in, a table made, what it
  holds, its version), each failure in plain words with the one command its admin runs where one does it; a try of
  the copy, every row counted on both sides, then rolled back; what will happen. The start that switches makes the
  copy for good before it serves anything. `--copy-database` and `--database-state`, and the API, do the same
  ([server.md](docs/server.md#a-database-server)).
- On a database server the first start makes what it needs: the database when the account may (in UTF-8, the account its
  owner) and its tables beside those another program keeps there; else one line says what is missing and the one command
  that does it. A start waits up to 90 seconds for a database server that does not answer yet. A first start cut short
  finishes at the next. Every release taken is tried from a clean server case by case ([testing.md](docs/testing.md)).
- The server's commands act on the database it serves from: `--add-player`, `--backup` and `--restore` given another
  one, or none, are refused in one line that says how to name it. `--add-player ID --admin --if-no-accounts` makes the
  owner's account only while that database has none, waiting for a database server still starting; the Helm chart's
  first account is made so, and a chart installed again on its database finds the accounts there.
- The results a cabinet sends while the database server does not answer are kept on the server's PC and written once
  it answers again, each once.
- The **Server** tab as four tiles, **Data**, **Network**, **Monitoring** and **Trust**: each a sentence of what is in
  use, two facts and the one key that changes it, its rows of facts behind **Details**; each change a step at a time
  in a sheet at the window's edge.
- Every setting of the server in one list, from the command line, the environment, the data folder's `settings.json`
  (its secrets apart in `secrets.json`, its owner's alone) or its default, shown on the **Server** tab with where it
  comes from; one the deployment gives is shown with its variable, and kept from change there. `GET` and
  `PATCH /api/v1/server/settings`.
- An operations port, 4729 on this PC: `/health/live`, `/health/ready` and, once turned on, `/metrics` in
  Prometheus' format (behind a token when one is set): the game's links, card logins by their result and how long
  they took, the stages kept and those not kept, the spool, the site's requests by route with their times. A Grafana
  dashboard (`deploy/grafana`), and the chart's ServiceMonitor.
- Trusted authorities: an internal authority's certificate added on the **Server** tab (or `OPENDMT3_TRUST_CA`, or
  `--trust-add`) is trusted by every connection the server opens in `verify` mode, beside the system's; a database
  server's client certificate. An authority whose serial number is outside RFC 5280 (a Samba domain's own) is taken,
  and its row says so with the next step.
- Signing in through other services, beside the server's own passwords: OpenID Connect providers (Keycloak,
  Authentik, Entra ID, Zitadel) and LDAP directories (Active Directory, Samba AD, OpenLDAP, 389 DS, FreeIPA)
  ([Signing in through other services](docs/server.md#signing-in-through-other-services)). The admin pages' new
  **Sign-in** tab adds each one a question a step in a sheet at the window's edge, its connection checked before it
  is kept (what failed said in plain words, with what to do), tests it and a person in it, and says the doors it
  serves (the players' site, the admin site, the launcher), who it lets in and what its last check found. Through a
  provider a person signs in on its own page; through a directory with their name and password there, on the usual
  form. A new person's account is made at their first sign-in, waits for an admin to let them in, or comes through an
  invitation alone, as the provider is set; each person is linked once, by the provider's own ID for them, never by a
  name or an e-mail.
- What a provider says, the server follows: its groups give the admin pages where it is set to, and a person it
  removed, disabled or left out of the groups that may sign in is blocked at their next sign-in or its next check
  (their sign-ins and tokens ended, a new card, the old one refused at a cabinet), then let back in by itself once the
  provider has them again. An admin's ban stays the admin's.
- The admin's one-use invitations, a link and its QR code, for a new account or to link one; **My account** lists a
  player's ways in, links another and unlinks one, never the last.
- The launcher signs in through them in the browser (**Sign in in the browser**) or on another device, a phone or a
  PC, with a code and its QR code (**Sign in on another device**), and on its command line (`--sign-in-browser`,
  `--sign-in-code`).
- Each provider's connection on the server's TLS ([Trusted authorities](docs/server.md#trusted-authorities)): the
  trusted authorities, its own authority's file, a client certificate when it asks for one, and the reason its last
  connection failed, in words.
- All of it in the API ([api.md](docs/api.md#the-admins-sign-in)) and on the command line (`sign-in`, the tab's twin);
  on Kubernetes, providers in the chart's values
  ([On Kubernetes](docs/kubernetes.md#signing-in-through-other-services)).

### Changed

- `settings.json`: an empty one starts the server with the defaults, and one an editor saved with a byte-order mark is
  read; one that is broken, or a value of the wrong kind, is refused in one line naming where it is, with what to do.

### Fixed

- A data folder the server may not write (a container's folder from the host owned by another user) stopped its start
  with a traceback: one line now names it, with the next step (in a container, the user's numbers for `chown`).
- The server stopped only its site at SIGTERM: in a container (its first process) the rest ran on until it was
  killed 10 s (`docker stop`, exit 137) or 30 s (Kubernetes) later, nothing closed, and elsewhere it ended halfway
  through its stop. It now stops as the admin page's Stop does, in about a second, exit 0; a start still waiting
  for its database server stops at once, its log saying what it waited for.

## [0.5.0] - 2026-12-01

Crews and the club's rankings on the players' site; on a display faster than 60 Hz, songs that run a frame each
refresh (120, 144, 180 and 240 Hz, and the exact rates between); and a new server whose first start, first pages and
first words just work, in the system's language.

### Added

- Crews, as the Platinum Crew service had them: **CREW** on the players' site, between **SONGS** and **DOWNLOAD**. A
  player makes a crew (its name up to 10 characters the game can show) and leads it; the leader finds DJs by name and
  invites them, or asks one in from their page, and a player joins on an invite (it waits seven days; declining one
  keeps that crew from asking again for seven days). A crew holds 30 members unless an admin sets 1 to 100. Its page
  has its emblem, from the game's own pictures in your client data, its crew points in all and this week, its places
  and its members by their points; its leader hands it over, removes a member, renames it, picks its emblem and
  disbands it, and a member leaves it. Home says your crew or the invites waiting, and a DJ's page their crew.
- Crew points: a member's session that kept a stage earns their crew its mode's bonus by the game's own table, once a
  card login; a member's points stay with the crew when they leave. **Rankings** gains **Crews**, every crew by its
  points in all or this week's.
- The admin pages' **Crews**: every crew by its points, and each crew's page with its members (a banned one too), its
  name, members' limit and emblem, the invites waiting, its crew points with an admin's change of them (with a reason)
  and their ledger, its changes, and disbanding it. A player's page says their crew.
- **Rankings** gains **This week** beside a mode's total (from Monday, on the server's clock), **Level** (every DJ by
  level, then the experience in it) and **By song** (each song's first three on a pattern, found as on **Songs**).
- The member card shows the way to the next level, and **My account** the experience left. **My account**'s
  **Security** shows the card number in its five groups of four, all but its end hidden until **Show**, and moves the
  account to a new card with the password: the old card stops logging in at once, the launcher takes the new one at
  its next PLAY, and the records, the DJ card, the MAX points and the crew stay. An admin moves a player to a new card
  on their page, which lists the cards they moved off and a cabinet's tries of each.
- A song list keeps the crews' emblems and crew point table when your client data has them (its version 2); a server
  before this release refuses such a song list in its own words, as one from a newer openDMT3.
- Each of these is in the API too ([api.md](docs/api.md#crews)).
- On a display faster than 60 Hz, a song, the tutorial and the attract loop's demo run a frame each refresh of the
  display (120, 144, 180, 240 Hz, and at the exact rate a display's signal has, such as 119.88 or 239.76), VSync on or
  off, following the display when the game's window moves to another screen or its rate changes: the notes, the
  judgement line and the judging move at its rate and a touch is read that often, and the game's animations (the
  judgement words, the rings, the combo, the HUD's effects) keep their own pace while they move each refresh too, their
  pictures changing 60 times a second as they were made. Every song ends, judges and scores as it does at 60. The menus,
  the song select and the results stay at 60. With **Frame pacing** set to the game's own, or with the CRT beam or black
  frames showing (a display at a whole multiple of 60 Hz from 120 up, VSync on), every state stays at 60.
- Where a song cannot run a frame each refresh (a client other than the one openDMT3 was measured on), its
  judgement line still moves at a faster display's refresh between the game's frames, the frame drawn again at each
  refresh with the line where it is then (VSync on, **Frame pacing** by openDMT3's clock, motion clarity off). The FPS
  counter then shows the pictures shown a second beside the game's frames (60 · 240 FPS).
- The launcher's **Screen** says the rate songs run at and why, a state and not a choice: the display's rate, or why
  they stay at 60 (the display set lower than it can run, Windows' dynamic refresh rate, motion clarity, the game's own
  frame pacing, another build of the game), with **Display settings** when the display can run faster than it is set.
- A new server's **Status** tab leads with its first steps: the song list read, a player added, the installer the
  **Download** page hands out and a launcher on this server, each with its lamp, its state and the one key that does
  it (to copy: the installer's folder, or in Docker the command that puts it there, and the address a launcher asks
  for). The group goes when every step is done, or for good with **Hide**, the same in the API.

### Changed

- The players' and admin sites open in the browser's own language on a first visit (Korean when the browser puts it
  before English, English for any other), the owner's first-run page too; the KOR / ENG switch's choice wins from then
  on.
- The one-line installs, the server's setup at the terminal, every command of `opendmt3-server` and `./dmt3 setup`'s
  wizard speak Korean on a system shown in Korean and English elsewhere; the logs stay in English.
- A first install never prints back a typed password, names the song list by one command (`catalog PATH`), and names
  every command as it can be typed where you are (by its whole path when `~/.local/bin` is not on PATH).
- **Rankings** on a new server opens on STAR's empty board with POP beside it, each view saying its own empty state.
- The **Download** page pairs the installer with this server: the address a launcher asks for (to copy), the game port
  and the players' site with its QR code; without an installer, a link to the project's newest release.
- On a server with no crew yet the admin's **Crews** says so and where crews come from, and a player's **CREW** pairs
  the form that makes one with Top crews, its three places drawn empty.
- A server the Helm chart runs names the cluster's commands in its first steps and the players' notices, not
  `./dmt3`'s.
- A server container started by hand (`docker run`) is told its own way to keep the players' address
  (`-e OPENDMT3_SITE_ADDRESS`), where it was told a setup it has none of.
- When the launcher's first-start guide finds no client data, DISC CHECK draws its empty list with the places it
  looked, and the two ways to choose, a folder or an archive, side by side.
- Where the songs stay at 60, the game's log says why in one line, with the one step that changes it.
- The safety net judges each frame by the song's own rate (240 frames at 240 Hz), and its toast says the rate it kept.
- The motion clarity hint names the two choices that keep the game at 60 frames a second.

### Fixed

- `./dmt3 setup` from a new clone could not finish: after the wizard built the clone's image, the steps after it went
  on asking for the published one, and Enter only tried again. They run the image it built; a new PC's missing image
  is the setup's to take, not a red line, and the wizard fits an 80 by 24 terminal.
- `opendmt3-server start` said the server ran as soon as its site answered, while the admin pages' listener could
  still fail and end it a moment later. It now says so only once every listener listens; a start that gives up ends
  the server it began and says which listener failed and why; and a program that answers on the site's port, but not
  as a web server does, no longer ends `start` or `./dmt3 check` in a traceback.
- In a container whose first process only sleeps, a stop waited 20 seconds on every uninstall; it now ends as soon as
  the server has.
- Setup kept naming the song list's step after a list was read from an archive.
- A long folder on the admin pages made a phone's page wider than the screen; it now breaks after its separators.
- The CRT beam or black frames chosen on one display held the songs at 60 on another where they could not run.
- A card's or a dialog's name was smaller than the words under it at some scales (Korean at 150 %), and a slider's
  number was cut in the smallest window at 125 % and 150 %.

## [0.4.2] - 2026-11-26

The launcher's and both sites' pages composed, with a card for each kind of content; a server package for each
system, with a one-line install that starts it; the in-game FPS counter in openDMT3's look where the game's FREE PLAY
was; and an audio offset that holds the notes and their judging behind the music.

### Changed

- The launcher's pages are composed, not stacked boxes: **Play** sets the ready check beside the player (their card,
  who plays, their records) and the last game the full width under them, under a head that says where PLAY plays in
  large words; **Help** sets its checks beside what to try when the game closes and its tools beside what puts back
  and takes away; **Launcher** sets playing without the window beside what openDMT3 is, under one General group with
  the language, the guide and the look for updates. On **Online**, another server's address, the sign-in (or who is
  signed in) and the connection test are parts of **Where you play**: once the server answers it is said under the
  choice with **Change**, the test's key stands at the group's title and its steps are on a card only once it runs.
  This PC's switch for the other PCs and the form that adds a player are rows of their groups, and the first-start
  guide's steps are one group each. No box holds a single control or a single key. In a small window a pair stands
  one under the other.
- Each card has a background and a shape that fit what it holds: the ready check and HELP's checks on a sunken screen
  with one lamp for the whole check after their name; the player's platinum member card on **Play** (its empty place
  says NO ID CARD); the last game and the records' scores on the game's black glass, cut at two opposite corners, the
  scores in the game's colour; the connection test with a rail down its edge; what openDMT3 is and what to try on a
  quiet plate named by a grey caption; what puts back and removes on a sunken tray; the players on a sheet under a
  band. **Online**'s where-you-play is the page's lead, cut deeper, the signed-in player's card in miniature and their
  name after its lamp. A choice and a tick are blue on the pages whose colour means a state (pink only for what
  failed or removes for good). Cards side by side end on one line, and no key stands in a card's cut corner.
- A card's and a dialog's name are as large as the words under them; every key of one role is one size on every page
  and dialog (one height, one room either side of its words), its words centred by their ink, and no key is stretched
  across its card.
- Both sites' pages are composed rather than stacked: each admin page opens on its head's figures, groups that go
  together stand side by side at one height, settings and facts are rows of their group (**Status**'s notice and
  maintenance, **Server**, **My account**), and no box holds a single key or fact. The notices stand under a page's
  head, its stage flush under the bar. Keys of one kind have one size and are as wide as their words (the sign-in's
  too), fields as wide as what they take, and every text is on one scale, a group's name never smaller than its rows.
- Each box of both sites has the shape and face of what it holds: figures on a status panel's sunken screen, lists as
  sheets under a dark band, scores and results on the game's black glass cut at two corners, the DJ card a platinum
  card held on its plate, facts on a quiet plate, and what removes or resets for good on a sunken tray where only its
  key is pink. A choice, a page's main key and one's own row are openDMT3's blue on every page.
- The release's files are named as the project's others are. The launcher's installer is
  `opendmt3-launcher-<version>-windows-x64-installer.exe` (it was `-windows-x64-setup.exe`). The server's
  `-linux-macos.zip`, which needed Docker or Python, is now a package for each system and processor,
  `opendmt3-server-<version>-linux-x64.tar.gz`, `-linux-arm64.tar.gz`, `-macos-x64.tar.gz` and `-macos-arm64.tar.gz`,
  each bringing its own Python, 7-Zip and the launcher's installer, as the Windows package does. The one-line installs
  on Linux and macOS take the package for the machine, with no Python needed, and take over a server an older line
  installed; Windows has one too, `opendmt3-server-<version>-windows-installer.ps1`, for the user, without an
  administrator. A first install by one of these lines ends with the server running and its site's and admin pages'
  addresses said: on Linux and macOS it asks for the owner's account in the terminal first (from a script, with no
  terminal, it makes none and says the one command that does), and on Windows the browser opens the admin pages'
  first-run page for it, as the package's own first start does; there `opendmt3-server` runs by name in the same
  window at once. With Docker, `./dmt3` runs from a clone of the repository or the release's source archive. The
  launcher's update files keep their names, `openDMT3-<version>-full.nupkg`: every launcher installed so far takes an
  update under that name alone. A server of 0.4.1 or older takes the newly named installer through
  `setup --installer FILE`.
- The README's Quick start is a short block for each way in: the launcher's installer for playing, and one line for
  each system, Docker or Kubernetes for a server, the rest in the guides. The guides answer the players' questions
  too (what leaves the PC, the project), and say how to check a download, where a server keeps its data and how to
  move it to another PC, how to remove it from Kubernetes, a first call to the API and a server package's first
  checks. The third-party parts and their licenses are in `docs/THIRD_PARTY_NOTICES.md`.
- The in-game FPS counter is a small card of the launcher's: FPS on the launcher's dark name tag, the frames a second
  large in its title face, the frame's length quieter, and the launcher's blue line along its foot; its numbers keep
  their places as they change. The number and the line turn amber in a half second the game falls short of 60. At the
  bottom right it now sits in the game's bottom right corner under the notes, where FREE PLAY was, clear of the
  results' frame line.
- The game no longer says FREE PLAY on its screens, as a PC takes no coins; only that label is left out, and the rest of
  each screen is drawn as before. A client other than the one openDMT3 knows keeps it, and the in-game log says so.

### Fixed

- The audio offset held a song's frames behind its music, which does not move its notes: the notes and their judging
  stayed with the music at any offset (since 0.2.0). The notes and the judging of the presses are now held behind the
  music by the offset, with any frame pacing, while the song's own sounds stay with its music. A new offset is reached
  over the song's first moments (a third of a second for 80 ms, two seconds for 500), the notes moving at three
  quarters of their pace until then.
- In Korean, a name whose Korean words another name shares was that other name's English (since 0.4.0): the
  installer's first step said SETUP, its update and the launcher's own UPDATES, **Game**'s card THE GAME'S FILES and
  a quick play that could not start YOU PLAY. Each now says what it says in English: INSTALL, UPDATE, GAME FILES,
  PLAY.
- The in-game bar's rest and click timing, a tap on its mark, a toast, the sound panel's double-click and the 3, 2, 1
  before a held song goes on moved in steps that grew with how long the PC had been switched on, up to 64 ms after
  six days (in every release since 0.1.0). They now keep their times to the millisecond.
- A word in a table of a Korean page no longer breaks in two when its column is narrow (the admin's page of a player
  broke "system"). On a phone, a table's cell that takes two lines starts its second where its first began, never
  under its label, and an English notice's label stands over its words, which keep their whole line.
- Figures on both sites keep their characters evenly apart in Chrome on Linux, where each was stepped by a whole pixel
  and a number opened inside itself (the Status page's game port read "487 25", its version "0. 4. 0").
- When the launcher's server could not listen for the game, it said its port was taken by another server whatever the
  reason. It now says what the system said: another program on the port, no free port on the PC at all, or a port the
  PC keeps from programs (as Windows keeps some), with the system's own reason in the log. A stop right after a start
  that failed no longer fails now and then.

## [0.4.1] - 2026-11-20

A song's notes wait with its music while the game is held in it; the in-game layer's buttons keep the pointer's
width on scaled displays, and its log no longer floods after the game loses its graphics device.

### Fixed

- After the in-game menu, the quit question or the sound panel was open during a song, or the game was minimised in
  one, the song's notes ran ahead of its music by as long as the game was held, and the song ended early by as much
  (in every release since 0.1.0). The notes now wait with the music and go on with it.
- In a small game window on a display scaled over 100 % (125 %, 150 %, 200 %), the in-game bar's buttons stay at
  least as wide as the pointer: their smallest size grows with Windows' scaling, as the pointer's does.
- The in-game log no longer grows by thousands of lines a second when the game cannot reset its graphics device
  after it was lost: a run of failed resets is said at its first, second, fourth, eighth try and on.

## [0.4.0] - 2026-11-19

The admin pages on a site of their own with a page for each player, a master volume and an equalizer in the launcher
and in the game, new ways to run a server, and TECHNIKA 3's look for the launcher and both sites.

### Added

- A master volume and a five-band equalizer on the launcher's **Sound** page, and every volume and band in the game
  (**SOUND** in the in-game menu), kept in one file: a change made in either shows in the other.
- A connection test of another server, step by step, on **Online** and as `openDMT3-cmd.exe --test-server [URL]`.
- Outside a song, a tap on the in-game overlay's handle, or a press held on it, brings the overlay bar.
- When the in-game menu, the question or the sound panel closes during a song, 3, 2, 1 in the middle of the screen
  before the song goes on.
- On the players' site, a picture of the player's own, a preview of the DJ card drawn as the game draws it, and
  **Remember my ID on this browser** at the sign-in.
- A page for each player on the admin pages, where every change to them is made: MAX points, the level the game
  shows, a ban with its reason (the game refuses the card, the site and the launcher say why), the DJ card, the
  picture, a new password and the list of changes made. The server keeps the MAX points a session earns.
- On the admin pages: the machine's CPU, memory and disk over the last day and when players play (**Status**), the
  site's requests (**Logs**), each player's last 14 days (**Players**) and the launchers signed in (**Connected**).
- A **Server** tab that restarts, stops or removes the server by asking what started it, or names the commands; an
  invite with a QR code on **Players** and from `./dmt3 invite`. Every admin page and control has its API call.
- A Windows server package and a one-line install for Linux and macOS, both without Docker and with the
  `opendmt3-server` command; the server's image for amd64 and arm64 at `ghcr.io/kanggu12/opendmt3-server`, which
  `./dmt3` now runs; and a Helm chart.
- The site over HTTPS through Caddy, which gets its certificate itself: `./dmt3 expose NAME`, `opendmt3-server expose`.
- `./dmt3 ports`, `repair` and `remove`, and guides for the internet, a closed network, Kubernetes and server questions.

### Changed

- The admin pages are a site of their own with a sign-in for admins alone, opening at **Status**; the players' site
  has no admin menu. The launcher's own server has an admin site too, opened signed in by **Online**, **Admin pages**.
- The launcher's menu is a column down the window's left, with **PLAY** at its foot.
- The launcher's forms follow the site's design, and its sign-in on another server works as the site's, with
  **Remember my ID on this PC**, one sentence for a wrong ID or password, and a banned account's reason.
- The launcher and both sites take on TECHNIKA 3's look: a stage behind each page's head, the cabinet's lamps, the
  game's score colour, gold and silver places, and the DJ card as a member's platinum card.
- Fewer words: no cards of instructions on the launcher's **Play** and **Controls** or on the site's pages, and the
  settings' hints say one fact each.
- Running the installer again over the same version offers **Uninstall** beside **Repair**.
- The release's files are named for what each holds and where it runs: `opendmt3-server-0.4.0-linux-macos.zip`
  (0.3.1: `opendmt3-server-0.3.1.zip`), `opendmt3-0.4.0-sha256sums.txt` (`opendmt3-0.3.1-checksums.txt`) and
  `opendmt3-launcher-0.4.0-openal-sources.zip` (`opendmt3-launcher-0.3.1-lgpl-sources.zip`).
- Backups, the CSV files and the song list are named in lowercase with the tool, what they are and their date:
  `opendmt3-backup-<date>-<time>-<kind>.sqlite`, `opendmt3-plays-<date>.csv`, `opendmt3-song-list.zip`.
- **Rankings** light each mode's key in its own colour (STAR's lime, POP's pink) and one's own row in openDMT3's blue.
- The in-game menu's rows and the sound panel's sliders are a finger's size: a tap above or below a knob moves it one
  step, a drag moves it from where it was, and a column's value or name only chooses it. **SOUND** shows it opens a
  panel, whose title goes back to the menu, and the panel uses the launcher's words (**MASTER**, **MUSIC**, **KEYS**).
- The overlay bar's X is quiet like the buttons beside it, and the overlay shrinks with the game in a small window.
- The launcher's and the installer's dialogs follow one rule: the main key is blue (a page's too; lime on the settings'
  pages) and says what it does, a question that changes or removes something starts on **Cancel**, pink is only for what
  failed, and the tab names the state (**Older version**, **Game open**, **Not installed**, **Done**). **Uninstall**
  asks **Remove** (settings, players and records stay) or **Remove all**; work under way, an unpacking or an uninstall
  included, is blue with moving stripes.
- The ready check, the **NET** lamp and **PLAY** follow what the launcher last learned: another server that did not
  answer, another server not chosen yet (**Connect** in place of **Sign in**), or a players' database that cannot be
  opened stop **PLAY** and say so; on **PLAY** the foot points at the check's line instead of repeating it.
- The settings' controls start on one line across **Screen**, **Sound**, **Controls** and **Game**, and across
  **Launcher** and **Help**; **Help**'s lines lead to the setting they name.
- After **Repair** puts back the launcher's own files, its one key starts the launcher again.
- In a tall window, **Last game** lists up to six cleared stages.
- The launcher's report is named in lowercase too: `opendmt3-report-<date>.zip`.

### Fixed

- The launcher no longer says "That did not work" now and then when a page is made again at once (in the guide, on
  connecting to a server): a timer of the page it replaced could run one of the new page's actions.
- **Copy** works over plain http on the network too (the API token shown once, the message to send a player), where
  the browser gives a page no clipboard.
- On a phone a date no longer breaks from its time, nor a figure from its unit.
- **Status** counts every account, as the Players list does, and says how many of them are disabled.
- After an account is made, the Players page's form is empty again.
- **Disc check** no longer offers openDMT3's own downloads (the launcher's portable zip, the server's packages, the
  OpenAL sources) as client data, whatever they are called: they are told by what they hold.
- **Who plays**'s list stays inside its card, and every drop-down's list is whole on the screen; the fifth upscale
  filter fits the smallest window; Tab scrolls the page to the control it reaches; the menu column no longer moves
  when the status line grows, which keeps to three lines.
- Korean lines no longer break inside a phrase, and a long folder path breaks after a separator, never inside a name.
- A dialog with a text box shows one keyboard mark: no ring on a key while the box has the keyboard.
- The installer's known failures (no room, no access, a missing file) are said in the person's language, and its
  window after a crash says **SETUP**.
- A small archive's progress no longer reads "1 MB of 1 MB" while it is under way.
- The launcher takes an `https://` address without a port as port 443, as a browser does.
- **QUIT THE GAME** in the game ends it within about a second, silent (a song held still) and the overlay bar saying
  the game is ending; it took 10 seconds, with the song playing on.
- A double-click on the in-game menu's **SOUND** no longer changes a value, and the wheel moves a sound value one step
  a notch with a touchpad too; under an open in-game panel the wheel and the right and middle buttons no longer reach
  the game.
- In a slow game (under 10 frames a second) the overlay bar stays under a pointer resting on it, and a click on its
  button while it is still coming down takes; it went from under the pointer, and the click went to the game.
- Two starts of this PC's server at once (**Open my records** and PLAY) no longer leave a second server holding the
  game's port.
- **Remove all** deletes openDMT3's own folder for playing too: the client copy PLAY made, its card and its settings.
- A power cut right after a save no longer leaves the launcher's settings empty, and the command line works past a
  `launcher.json` it cannot read.
- The API takes each field of a body as its JSON kind and refuses another with the field named (`400 bad_request`):
  a name sent as `null` or `5` is no longer kept as the text `None` or `5`.
- JSON nested past any depth answers `400 bad_request` instead of failing with a traceback in the log, and a JSON body
  past 64 KB gets the API's own `413 too_large`.
- A number such as `?page=²` and a folder's path with a NUL character answer `400` instead of failing; the **Logs** tab
  goes on without a filter it cannot read.
- A read-only token signs itself out; a token's name on two lines and a cabinet's name past 32 characters are refused
  in words, where they were changed in silence.
- `/api/v1/songs/abc` and `/api/v1/djs/-1` answer `unknown_song` and `unknown_player`, a caller past its share is told
  "1 second" (the launcher says it in its own words, in Korean too), `GET /health` is never kept by a cache, and the
  OpenAPI document lists every status and field the answers have.

### Security

- No page of either site can be shown inside another site's frame.
- Wrong passwords hold back an ID at the address they came from, and the whole address only after 30, so the other
  players behind one address (a game centre's) go on signing in; in 0.3.1 five held back all of them.
- `POST /api/v1/players` gives admin rights only for `"is_admin": true`; in 0.3.1 any value but `false`, `0`, `null`
  or an empty one did, the text `"false"` too.

### Upgrading from 0.3.1

- The admin pages leave the site's port for `http://127.0.0.1:4731/`, on the server PC alone. To open them to the
  network: `./dmt3 setup --admin-network yes` (Docker) or `--admin-host 0.0.0.0` (Python); to the internet:
  `./dmt3 expose NAME --admin-public`, at `https://NAME:4731/`. `--admin-on-site-port` keeps them on the site's port
  too, at `/admin/`.
- Old `/admin` bookmarks on the site's port go on to the admin site from wherever it can be reached.
- Backups made before keep their names (`openDMT3-<date>-<time>-<kind>.sqlite`) and stay listed, restorable and
  deletable; a song list saved as `openDMT3-song-list.zip` is read as before.
- Players and launchers stay signed in. Admins sign in again on the admin site, which keeps its own sign-in; signing
  out on either site ends the account's sign-ins on both.
- The server upgrades its database on its first start, after keeping a copy beside it
  (`openDMT3.sqlite.v8-<date>-<time>.bak`). 0.3.1 refuses the upgraded database: that copy is the way back.
- **Music** sounds as before at the same value, on the game's own curve, which the in-game panel follows.
  **Keys** (the key sounds) start at 100 %, as loud as before: the game never applied its key sounds' setting.
- The admin pages take TCP 4731 (`--admin-port`, `./dmt3 ports --admin`). With Docker, when the site or the game
  already has 4731, the first `./dmt3 up` gives the admin pages the next free port and says so.
- A 0.3.1 launcher tells a banned player the reason too: the server's sentence carries it.

## [0.3.1] - 2026-11-17

### Added

- The server has a download of its own, `opendmt3-server-0.3.1.zip`: what a server needs to run with Docker Compose
  (`./dmt3 setup`) or with Python, with its guides, and none of the launcher's parts or the tests. Unpacked, it runs
  as a clone of the repository does.
- The release notes start with a table of the release's files: what each is and who it is for, with
  `opendmt3-0.3.1-checksums.txt` holding the SHA-256 of every file.

### Changed

- The release's files say which part they are and of which version, in lowercase:
  `opendmt3-launcher-0.3.1-windows-x64-setup.exe` is the launcher's installer, and the source archives of the two LGPL
  libraries the launcher brings are one `opendmt3-launcher-0.3.1-lgpl-sources.zip`, no longer two files beside the
  installer. The launcher's update files keep their names, which every installed launcher reads, and `RELEASES`,
  a feed file no launcher of openDMT3's reads, is no longer published.
- A server hands out its installer under the release's name with its own address after it
  (`opendmt3-launcher-0.3.1-windows-x64-setup-dmt.example.org-443.exe`), and takes an installer put in its downloads
  folder under the release's name as it is: of the installers there, the newest version is handed out. One put there
  by an earlier setup keeps being handed out.
- The launcher's and the installer's messages name the openDMT3 installer, not a file name of one release.
- The notice on the launcher's **Launcher** page, the site's footer and the README says: openDMT3 contains no game
  data, and if the copyright holder requests it, this project may be made private or shut down.

## [0.3.0] - 2026-11-13

### Added

- Every finger on a touch screen plays, as on the cabinet: openDMT3's own touch screen library takes the place of the
  cabinet's in openDMT3's copy of the client, so the game reads each finger on its window, and the mouse as one point,
  where it read one point from the mouse before. A long note held with one finger stays held while others tap, a
  finger down as another comes up is a press, and a touch on the overlay bar or its panels never reaches the game.
  Tried with made-up touches under Wine; a real touch screen has yet to try it.

### Changed

- The methods openDMT3 puts in Direct3D's tables are looked at every frame and put back if Direct3D fills a table in
  again, as it was seen to do in another build of the game, so the frames stay paced and the picture's passes stay on.
- The launcher is laid out as OpenDMTQ's PC client and openDMT3's own site are: the pages' names in a bar across the
  top, in English in both languages and reached by the keyboard, each page's title scrolling with its parts on cards
  with a cut corner, **Check again** at the ready check's title, and a page's main button quiet beside a lit **PLAY**.
  The first-start guide's steps stand across the top, with **Skip**, **Back**, **Next** and the last step's **PLAY** at
  its foot.
- The overlay bar slides down out of the game's top edge and back up into it, in about a fifth of a second, as
  OpenDMTQ's does, turned back from where it is when the pointer comes back and at once with Windows' animation
  effects off; the menu and the quit question come out from under it as sheets hanging from its foot, and the notice
  and an FPS counter in a top corner move down with it. A handle at the game's top centre shows where it comes from.
- The FPS counter is one line, at the bottom right beside the game's FREE PLAY, below the notes (where it was, half
  of a note at the right end of the lowest row came under it), and its words read on the game's brightest screens.
  The quit question's QUIT THE GAME is quiet until the pointer or the keys are on it, and a notice that comes during
  a song waits for the song's end, so nothing of the overlay covers the groove meter while you play.
- Words as the menu and the guides say them: a page by the menu's name (the ONLINE page), **Last game**,
  **FPS counter**, the overlay bar and its handle, **Open my records**, **Open on the site**, the site's address.

### Fixed

- A cabinet's client of the China region is told apart, and said not to work here: the launcher took it for a modified
  PC client and made it ready, and the game then stopped at the cabinet's USB lock.

## [0.2.0] - 2026-11-13

### Added

- **Low latency** on the Sound page, on by default: while the game runs, Windows mixes the sound of the game's output
  device in the shortest steps its driver allows (2.7 ms with Windows' own audio driver, where 10 ms is usual), and
  the page and `--status` say the steps the last game's sound went in.
- **Mixer** on the Sound page: the game's sounds mixed by Windows' DirectSound (the default), or by OpenAL Soft through
  DSOAL, sharing the device or with it to itself (**Exclusive**); when OpenAL Soft cannot open the device, the game plays
  through DirectSound and the page says so. Each release carries the two libraries' source archives.
- **Drawn at** on the Screen page: **Screen size** has the game draw its picture at its size on the screen (1800x1080
  on a 1920x1080 screen, 3600x2160 at 3840x2160) rather than at its own 1280x768 enlarged after, so what moves,
  scales or turns lands on the screen's own pixels. The game is answered its own sizes wherever it asks, and its
  videos are drawn to the larger picture with the rest. **1280×768** stays the default; `--set render_size=display`.
- **Anime4K** among the Screen page's upscale filters: the small model of Anime4K's CNN x2, a neural network made for
  drawn art, doubles the game's picture, which is then fitted to the window. `--set upscale=anime4k`.
- An audio offset on the Sound page (0 to 500 ms, `--set audio_offset=`), for a sound device that plays late such as
  Bluetooth headphones: with the frames locked to the music, a song's notes and their judging are held that much
  behind its music.
- Motion clarity on the Screen page, an experiment off by default, offered on a display at a whole multiple of 60 Hz
  from 120 up: each frame shown over its refreshes as a CRT's rolling beam (from the Blur Busters CRT beam simulator)
  or with black frames between, for moving notes that smear less (`--set motion_clarity=`).
- The flip model in the Screen page's Advanced, an experiment off by default: in a borderless full screen, the game's
  frames handed to Windows by Direct3D 9Ex's flip swap chain instead of copied, the way to Windows' independent flip
  and a display's variable refresh rate (`--set flip_model=`).

### Changed

- With the frames locked to the music or even, each frame starts just in time for its turn instead of right after
  the frame before, so the touch it carries is read later and shows sooner.

### Fixed

- A switch between full screen and a window during a song, or any other reset of the game's graphics device, no
  longer moves the music lock's target: the lock keeps the song's start through it, and wins the pause back as it
  does any stall.
- Locked to the music on a 60 Hz display with VSync on, a song's notes catch up with its music after a stall, such
  as the game's own load or a busy PC, and after a frame that missed its refresh: a frame is left unshown now and then,
  at most one in six, until the notes are within a frame of the music. Before, such a display could not show frames
  sooner, and each stall or missed refresh left the notes that much further behind the music for the rest of the
  song; at 59.94 Hz they also fell a millisecond a second further behind. On a 50 Hz display, where the game's 60
  frames a second do not fit, the notes now keep up with the music instead of falling further behind every second.

## [0.1.1] - 2026-11-13

### Added

- The README and the guides in pictures: the game with openDMT3's parts over it, the server and its clients, the
  ways to play and to run a server, the first start in three steps, and charts of what was measured.
- Playing on Linux: the player's guide says how the launcher runs under Wine, with the steps the project's own tests
  take and what has not been tried.

### Changed

- What you bring to play is called the client data: the game's PC client and its files, in a folder or in an
  archive. The launcher, the site, the setup wizard and the guides say so in English and Korean, and each card on
  DISC CHECK says whether it is client data in a folder or in an archive.
- The README and the guides have one path for playing and one for running a server, each complete on its own: the
  player's guide from the installer to PLAY, and the server guide with a server in the launcher, with Docker or with
  Python, and how to update it. The client data guide says which client data plays, with what its card says.

## [0.1.0] - 2026-11-13

### Added

- A launcher for Windows 10 and 11 that plays your own DJMAX TECHNIKA 3 game folder as it is, with a mouse or a
  touch screen: it finds the folder, or an archive holding it, says what each one is, unpacks an archive with 7-Zip,
  and only reads the folder.
- A card reader of its own in place of the cabinet's, which logs the player in. In the game, a bar and a menu at the
  top in the game's own look, the picture's shape and filters (FSR 1, NIS, FXAA, SMAA), frames paced to the music,
  and the sound held while the menu is open.
- A game server of its own for card logins, records, MY RECORD and BEST RECORD, DJ cards and rankings, with the song
  list taken from your own game files. The launcher runs one on the same PC; on a server PC it runs with Docker
  Compose (`./dmt3`, with a setup wizard) or with Python.
- A site for the players (rankings, songs, DJ pages) and admin pages, with an API for everything they do.
- Updates inside the launcher, signed by the project, and an installer with repair and removal, in English and
  Korean.

[Unreleased]: https://github.com/kanggu12/openDMT3/compare/v0.8.1...HEAD
[0.8.1]: https://github.com/kanggu12/openDMT3/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/kanggu12/openDMT3/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/kanggu12/openDMT3/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/kanggu12/openDMT3/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/kanggu12/openDMT3/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/kanggu12/openDMT3/compare/v0.4.2...v0.5.0
[0.4.2]: https://github.com/kanggu12/openDMT3/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/kanggu12/openDMT3/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/kanggu12/openDMT3/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/kanggu12/openDMT3/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/kanggu12/openDMT3/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/kanggu12/openDMT3/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/kanggu12/openDMT3/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/kanggu12/openDMT3/releases/tag/v0.1.0
