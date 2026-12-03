# Running a server

For server owners. A server keeps the players' logins and the stages they clear, for the cabinets that connect to it,
and runs the players' site with the rankings, the songs, each DJ's page and the launcher to download, and the admin
pages, a site of their own for the owner. One process does all of it: the game connects on port 4725, players and
launchers on port 4730, and the admin pages answer on port 4731, on the server PC alone unless you open them
([The admin pages](#the-admin-pages)).

To the server, each game that connects is a cabinet, the arcade's name for the machine: a PC playing through the
launcher is one. The server knows each by the address it connects from, and the site's **Home** page and the admin
pages' **Connected** list them.

You do not need a server to play alone: the launcher has one inside for that ([Playing on your PC](install.md), the
player's guide). Run one when others play from their own PCs, in one of these ways, each the same server:

| Way | Where it runs | For |
| :--- | :--- | :--- |
| [In the launcher](#in-the-launcher) | The launcher's own server on a Windows PC, while the launcher is open | The other PCs on that PC's network |
| [On Windows](#on-windows) | The Windows server package, `opendmt3-server.exe`, or its one-line install: no Docker, Python or launcher needed | A server that stays on, on a Windows PC |
| [On Linux or macOS](#on-linux-or-macos) | The server's package for the machine (x64 or arm64), or its one-line install: no Docker or Python needed | A server that stays on, on a Linux machine or a Mac |
| [With Docker](#with-docker) | Docker Compose with `./dmt3` from a copy of this repository, on Linux, macOS, or Windows in WSL 2, from the published image | A server that stays on, for every player who can reach it |
| [With Python](#with-python) | Python 3.10 or newer, from a copy of this repository | Working on the server, or a machine no package is made for |
| [On Kubernetes](kubernetes.md) | The Helm chart, from the published image | A cluster you run already |

A first run speaks the language the system is shown in, Korean or else English: the one-line installs, `./dmt3 setup`'s
wizard and every command of `opendmt3-server` (setup, start, stop, status, the song list, the firewall and the rest),
Korean where Windows is shown in Korean, or elsewhere where the terminal's locale is (`LANGUAGE`, `LC_ALL`,
`LC_MESSAGES` or `LANG`, the first one set). `./dmt3`'s other commands and the logs stay in English.

The other guides for server owners: [Playing from outside your home](internet.md) (a name, the router, HTTPS),
[A closed network](closed-network.md) (no internet), [On Kubernetes](kubernetes.md) and
[Questions and answers](faq.md#for-server-owners).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/ways-to-host-dark.svg">
    <img alt="Three ways to run a server, each the same server: in the launcher, by turning on Open this PC's server on its Online page, for the other PCs on its network while the launcher is open; the server's package for Windows, Linux or macOS, on x64 or arm64, without Docker or Python, opendmt3-server start, or its one-line install; the published image, with Docker Compose from a copy of this repository, ./dmt3 setup, a wizard in the terminal, or with the Helm chart on Kubernetes. Each way it is the game on port 4725, the site and its API on port 4730, one SQLite file or a database server, and the song list read once from the client data." src="images/ways-to-host-light.svg" width="100%">
  </picture>
</p>

## What you need

- A PC that stays on. On Windows, Linux or macOS: the server's package for it, nothing else. With Docker: Docker with
  Compose v2 and Python 3 (`./dmt3` is a Python script), on Linux, on macOS, or on Windows in WSL 2. With Python:
  Python 3.10 or newer. In the launcher: the launcher on a Windows PC, nothing else.
- The server: the release's package for your system and processor, each bringing what the server needs and nothing
  else: `opendmt3-server-0.7.1-windows-x64.zip` on Windows, `opendmt3-server-0.7.1-linux-x64.tar.gz` or
  `opendmt3-server-0.7.1-linux-arm64.tar.gz` on Linux, `opendmt3-server-0.7.1-macos-x64.tar.gz` (Intel) or
  `opendmt3-server-0.7.1-macos-arm64.tar.gz` (Apple silicon) on a Mac; with Docker or Python, a copy of this
  repository (a clone, or the release's source archive).
- The database: the data folder's SQLite file, with nothing to set up; or a database server of your own, PostgreSQL
  13 or newer, MySQL 8.0.23 or newer, or MariaDB 10.6 or newer ([A database server](#a-database-server)).
- Memory and processor: the server held about 100 MB with 64 cabinets and 20 visitors at once
  ([Many players at once](#many-players-at-once)); its site works on two threads, and reading a song list uses up to
  eight cores.
- Your own client data on the server PC, in a folder or an archive, or the song list the launcher saved from it
  ([what a server takes](client-data.md#what-a-server-takes)). The server keeps only the song list.
- The launcher's installer, `opendmt3-launcher-0.7.1-windows-x64-installer.exe`, from the
  [releases](https://github.com/kanggu12/openDMT3/releases/latest), to hand out from the site (every server package
  brings it).

## In the launcher

A PC that plays can be the server for the other PCs on its network, with nothing else to install.

1. On that PC, add the players on the launcher's **Online** page (each an ID, a DJ name and a password), then turn on
   **Open this PC's server**. The page lists this PC's addresses on the network, such as `http://192.168.0.5:4730`.
2. On each other PC, in the launcher's **Online** page (or its first-start guide's **LOG IN**), choose **Another
   server**, type one of those addresses, **Connect**, and sign in with a player made on the first PC.
3. When Windows asks whether openDMT3 may use the network, allow it on private networks.

The server runs while that launcher is open, and keeps its logins and records in
`%AppData%\openDMT3\server\openDMT3.sqlite` on that PC, with a backup a day beside it. Its song list is read from
that PC's own client data when the launcher opens, so the first PLAY does not wait for it. The other players open the
same addresses in a browser for the site.
[Playing on your PC](install.md#with-the-other-pcs-on-your-network) has the player's side.

## On Windows

On a Windows 10 or 11 PC of its own, without Docker, Python or the launcher: the release's
`opendmt3-server-0.7.1-windows-x64.zip`, from the [releases](https://github.com/kanggu12/openDMT3/releases/latest).
It brings its own Python, the official 7-Zip, and the launcher's installer of the same release to hand out. One line
in PowerShell installs it for your Windows user, with no administrator's rights:

```powershell
irm https://github.com/kanggu12/openDMT3/releases/download/v0.7.1/opendmt3-server-0.7.1-windows-installer.ps1 | iex
```

It takes that zip, checked against the release's SHA-256 sums, into `%LOCALAPPDATA%\Programs\opendmt3-server` and puts
that folder on your PATH, so `opendmt3-server` runs by name in that window and in new ones; the data folder is `data`
in it. A first install then starts the server in the background, and while it has no account the browser opens the
admin pages' first-run page on this PC (`http://127.0.0.1:4731/`), where you make the owner's account
(`opendmt3-server setup --admin BOSS` makes it in the terminal instead, its password printed). The same line again,
or a newer release's, starts the new version once, then stops the running server, puts the new version in place with
the data as it was and starts it again; a download or a package that does not start leaves the running server as it
was. `$env:OPENDMT3_SERVER_UNINSTALL = '1'` before the same line stops the server, takes out its firewall rules and
removes the program and its PATH entry, and keeps the data. By hand instead:

1. Unpack the whole zip into a folder of your own (for example `C:\openDMT3-server`), and start
   `opendmt3-server.exe`. The server runs in its window; on the first start your browser opens the admin pages on this
   PC (`http://127.0.0.1:4731/`), where you make the owner's account.
2. Start **Open the firewall.cmd** (Windows asks for an administrator's yes): it opens TCP 4725 and 4730 for private
   networks (`opendmt3-server firewall --public` for public ones too, `--remove` takes the rules out). The admin
   pages' port, 4731, stays closed: they are for this PC, until `opendmt3-server setup --admin-host 0.0.0.0` opens
   them to the network (Windows then asks for their rule the same way).
3. The song list: the admin pages' **Song list** (folders of this PC, an archive, or an upload), or
   `opendmt3-server catalog D:\path\to\client\data` in a terminal in the folder.
4. The admin pages' **Players** makes the players' accounts, and shows the address players open with a QR code.

The data folder is `data` beside the program: the database, its backups, the log (`data\logs`, a new file every 2 MB,
three kept), the settings and the installer the **Download** page hands out. **Start in the background.cmd** and
**Stop the server.cmd** are the program's own `start` and `stop`, and `stop` also stops a server started in its
window. The same commands run on Linux and macOS ([On Linux or macOS](#on-linux-or-macos)):

| Command | Does |
| :--- | :--- |
| `opendmt3-server` or `opendmt3-server run` | Runs the server in this window until it closes (Ctrl+C, or `stop` from another one); `--no-browser` |
| `opendmt3-server start`, `stop`, `restart`, `status`, `logs` | In the background (`--browser`: the owner's first-run page opened too while there is no account, as the Windows one-line install's first start does); stops the running one, however it was started; runs it again where it ran (its window, or the background); whether it runs and answers, with its addresses; the last lines of its log |
| `opendmt3-server setup [--address A] [--game PATH] [--installer FILE] [--admin ID [--password P]] [--game-port N] [--web-port N] [--admin-port N] [--admin-host ADDRESS]` | The players' address, the song list, the installer to hand out, the first account, the ports (`--admin-port 0` turns the admin pages off), who may open the admin pages (`--admin-host 0.0.0.0`: the network too; `127.0.0.1`: this PC again); each only when given, and two parts never on one port. With no account yet and a person at the terminal, it asks for the owner's account and makes it there, each answer it refuses asked again and the password typed twice (a PC with no screen needs no browser) |
| `opendmt3-server invite` | The address players open, with its QR code |
| `opendmt3-server firewall [--remove] [--public] [--print]` | Opens the game's and the site's ports in Windows' firewall as an administrator (the admin pages' port too, only while they are opened to the network); elsewhere prints the commands for ufw and firewalld |
| `opendmt3-server expose NAME [--admin-public]` | The site over HTTPS behind Caddy on this PC; the admin pages too, at `https://NAME:4731/`, only with `--admin-public`; with `--cert FILE --key FILE` the site's own certificate in place of an authority's ([Playing from outside your home](internet.md#without-docker)) |
| `opendmt3-server catalog PATH [--save FILE]`, `add-player`, `backup`, `backups`, `restore NAME` | The server's own `--catalog`, `--add-player`, `--backup`, `--backups` and `--restore` on this data folder |
| `opendmt3-server copy-database URL [--replace]`, `database-state` | The server's own `--copy-database` (the **Server** tab's Try the copy; the password from `OPENDMT3_DB_PASSWORD`) and `--database-state` on this data folder ([Settings](#settings)) |
| `opendmt3-server trust`, `trust-add FILE`, `trust-remove FINGERPRINT` | The trusted authorities: listed, added from a PEM file, taken away ([Trusted authorities](#trusted-authorities)) |
| `opendmt3-server sign-in COMMAND ...` | The server's own `sign-in` on this data folder: the sign-in providers and the players' ways in ([Signing in through other services](#signing-in-through-other-services)) |
| `opendmt3-server repair`, `remove [--delete-data]` | The checks with their fixes; removing the server ([Removing a server](#removing-a-server)) |

`--data FOLDER` before the command uses another data folder (or `OPENDMT3_DATA`).

## On Linux or macOS

On a Linux machine, x64 or arm64, with the GNU C library 2.28 or newer (Debian 10, Ubuntu 20.04, RHEL 8 and newer), or
a Mac, Intel or Apple silicon, without Docker or Python. One line installs the release's package for the machine,
checked against the release's SHA-256 sums, into `~/.local/share/opendmt3-server`, and puts the command
`opendmt3-server` in `~/.local/bin`. That command hands the server its own path (`OPENDMT3_SERVER_COMMAND`, written by
the install, never set by hand), so while the folder is on no PATH every command the server names is its whole path.
A first install then asks for the owner's account in the terminal (its ID, then its password twice; left empty, one is
made and printed, and one typed is never shown back) and starts the server:

```sh
curl -fsSL https://github.com/kanggu12/openDMT3/releases/download/v0.7.1/opendmt3-server-0.7.1-linux-installer.sh | sh
```

(on macOS the release's `-macos-installer.sh`). From a script, with no terminal, it makes no account and says the
command that makes one, `opendmt3-server setup --admin BOSS` (its password printed); the server starts all the same,
and the admin pages' first-run page on this PC makes it too. Its commands are the Windows package's
([On Windows](#on-windows)); the data folder is `~/.local/share/opendmt3-server/data`. The same line again, or a newer
release's, starts the new version once, then stops the running server, puts the new version in place and starts it
again, with the data as it was; a download or a package that does not start leaves the running server as it was. It
takes over a server an older release's line installed with Python of its own, the data kept. `sh -s -- --uninstall`
after the pipe's `sh` removes it and keeps the data.

By hand instead: the release's `opendmt3-server-0.7.1-linux-x64.tar.gz`, `opendmt3-server-0.7.1-linux-arm64.tar.gz`,
`opendmt3-server-0.7.1-macos-x64.tar.gz` or `opendmt3-server-0.7.1-macos-arm64.tar.gz`, each one folder that brings
its own Python, the site's libraries, the official 7-Zip and the launcher's installer to hand out:

```sh
curl -fLO https://github.com/kanggu12/openDMT3/releases/download/v0.7.1/opendmt3-server-0.7.1-linux-x64.tar.gz
tar -xzf opendmt3-server-0.7.1-linux-x64.tar.gz
cd opendmt3-server-0.7.1-linux-x64
./opendmt3-server setup --admin BOSS
./opendmt3-server start
```

Its data folder is `data` beside the program. **Downloaded with a browser**, macOS keeps the programs in the folder
from starting until they are let through: `xattr -dr com.apple.quarantine opendmt3-server-0.7.1-macos-arm64`. curl,
as above, leaves no such mark.

## With Docker

On Linux, macOS, or Windows in WSL 2. It needs Docker with Compose v2 and Python 3 (`./dmt3` is a Python script, with
nothing to install), and a copy of this repository: a clone, or the release's source archive (**Source code** on its
page), unpacked. The server itself is the published image of that copy's version:

```sh
git clone https://github.com/kanggu12/openDMT3.git
cd openDMT3
./dmt3 setup
```

Every command below runs in that folder.

A wizard in the terminal, one question a page, each answer's meaning shown as you give it. Esc goes back a page,
Enter on to the next:

1. **Welcome**: what will happen, and what you need: Docker, and your own client data (a folder or an archive), or a
   song list the launcher saved.
2. **Docker and ports**: Docker, Compose and the ports 4725, 4730 and 4731, each problem with its fix (`r` checks
   again).
3. **This server's address**: the addresses this PC has, and the site and game addresses the other PCs use at the one
   you choose.
4. **Who may open the admin pages**: this PC only (the usual), or the other PCs on its network too (a server PC with
   no screen of its own is run from another PC that way).
5. **The first admin account**: its ID (1 to 8 letters or digits). A database that has accounts already makes none.
6. **The admin's password**: typed twice, or left empty and made for you, shown once at the end.
7. **The song list**: type or paste a path (Tab completes; a Windows path such as `C:\Games\...` works under WSL)
   to your client data's folder (or a folder above it), an archive holding it, or a song list the launcher saved, or
   pick one found on the Desktop, in Downloads or Documents (Windows' too, under WSL) with Up and Down. It is looked
   at as you type, and says its one line: `Client data in a folder, original PC client, 177 songs: ready`, then the
   song list, the jackets and the DJ cards. An archive with a password gets a box for it. Links inside the client
   data's folder are followed: the folders they point into are mounted read-only too. Empty: none now.
8. **The installer to hand out**: the one `./dmt3 build` left, a file (an
   `opendmt3-launcher-0.7.1-windows-x64-installer.exe` downloaded from the
   [releases](https://github.com/kanggu12/openDMT3/releases/latest)), or none for now, with its version and size.
9. **Confirm**: every answer on one page; a number goes back to change it.
10. **Setting up**: the image, the data folder, the account, the song list, the jackets, the DJ cards, the installer,
    the server and the check, each on its own line.
11. **Done**: the site's address on this PC and for the other PCs, the admin pages' address, the admin's ID and
    password, and what to do next.

A terminal that cannot draw the pages (`TERM=dumb`, a window smaller than 64 by 20) gets the same pages as numbered
prompts. With options, or from a script, `setup` asks nothing:

```sh
./dmt3 setup --game /path/to/client/data --installer opendmt3-launcher-0.7.1-windows-x64-installer.exe
```

It does these, in order; run again, each one that is done already changes nothing:

- gets the server's image first, before anything runs in a container: the one published for this version
  (`ghcr.io/kanggu12/opendmt3-server`, for amd64 and arm64), pulled; built from this copy when it cannot be pulled,
  or with `--build`, always as `opendmt3-server:local` (`packaging/docker/build.yaml`), never under the published
  name;
- keeps the site's address as the players reach it (`--address ADDRESS`: this PC's address on the network, a name,
  or a whole `https://...` address behind a proxy), so the message to send a player carries it; with `--game-port`
  and `--web-port`, the ports first ([Ports](#ports)); with `--admin-network yes`, the admin pages on the other PCs
  of the network too (`ADMIN_BIND=0.0.0.0` in `.env`; `--admin-network no` keeps them on this PC again);
- makes the data folder;
- makes the first (owner's) account `BOSS` with the admin pages and prints its password (`--admin ID` for another
  ID, `--password` to give one; nothing is made when the database has accounts already): in Docker the admin pages'
  first-run page never sees a visit from the server PC, so the account is made here, and no browser on the server PC
  is needed;
- imports the song list (`--game PATH`: the client data in a folder or an archive, or a song list the launcher
  saved);
- puts the installer on the site's **Download** page (without `--installer`, the one `./dmt3 build` left, when there
  is one);
- starts the server (`--no-start` to leave it stopped).

Run it again with `--game`, `--installer` or `--address` for a new song list, a new installer or another address.
When a step fails, the setup stops there and says which: Docker not answering (`./dmt3 doctor` names what is
missing), the image that cannot be pulled or built, or Compose's own words when it cannot read the data volume (a
broken `.env`, say).

### The song list

A server takes one thing from the client data: the song list (titles, composers and levels), which holds the jackets
and the DJ cards (their tables and pictures) too. Nothing else: no charts, music or videos, since every player has the
whole game on their own PC. The jackets and the DJ cards are optional: without the jackets the songs show without
them, without the DJ cards every DJ card keeps the basic icon and plate, and with no song list at all the site shows
song numbers. Each part is one line when it is read; a part that is missing says what still works, and its details go
to `catalog.log` in the data folder.

It comes from any of these, by what it is, not by its name ([The client data](client-data.md) has the forms and
each line):

| What | How it is read |
| :--- | :--- |
| Your client data in a folder, at the path or up to four levels below it (a copy of a cabinet's drives included) | Where it is, read-only, each file as the game reads it; names in any letter case, as Windows reads them |
| Your client data in an archive (a split one by its first part; one inside another, two levels at most; one with a password) | Its entries listed first; only the files the server needs taken out into a folder of the reading's own, read there and removed |
| A song list the launcher saved (**Game**, **Save the song list...**, or `--save-song-list`), or `./dmt3 catalog PATH --save FILE` made | Checked as an upload from anyone and taken in whole, or not at all |

Whatever came in, the server keeps the same files, so a song list taken in gives byte for byte what reading its
client data gives. What comes in is untrusted:

- **An archive's entries** with an absolute path, a drive letter, `..`, a device name, a stream or a link are
  refused, and so is more than the free space holds. Its password is asked for at the terminal, passed to the
  container by name only, and given to 7-Zip on its standard input, never on a command line.
- **A song list** holds only its own names and kinds, its sizes are capped, its tables' shapes checked, and every
  picture decoded and encoded again; nothing changes until all of it passed.

After a game update, or from another PC's client data:

```sh
./dmt3 catalog /path/to/client/data          # the client data in a folder
./dmt3 catalog ~/Downloads/technika.7z.001   # in an archive, a split one by its first part
./dmt3 catalog opendmt3-song-list.zip        # a song list the launcher saved
./dmt3 catalog /path/to/client/data --save . # save a song list here, for a server elsewhere
```

It looks at the path first, as the wizard does, then imports it into the server's data folder; a running server shows
the new list at once. The path is mounted read-only into a container that goes away, with the folders the client
data's links point into. That container runs as the server's own user, which owns the data folder, whenever that user
can read the path (and write where `--save` writes). It runs as root only when it must (a folder only its owner may
read, such as WSL's Windows drives), and then root only reads: the data folder (or the saved file's folder) is written
by that folder's owner alone, never through a link left in it. The server's image has the official 7-Zip, with its
license.

The admin pages' **Song list** is the page for it:

- what the server takes and whether it has it, part by part;
- **Found on the server PC**: the client data the server sees (the folder kept for it, and outside Docker its user's
  Downloads, Desktop and Documents), each with its one line and **Import**, asked first;
- **Another folder on the server PC**: a path box with its quick folders and a folder browser (in Docker, where the
  server sees only the folder kept for it, the page names `./dmt3 catalog PATH` instead);
- **Upload a song list**, up to 64 MB.

When the server's own user can read the client data's folder, the wizard (or `--keep-game`) keeps it mounted read-only
(`GAME_DIR`, and `GAME_LINKS` for the folder its links point into, in `.env` beside `compose.yaml`), so it is found
there. The admin pages' **Status** has the **Song list** card: when each part was last read, how many there are,
what is missing and why, and where it came from. The API's twins are `GET` and `POST /api/v1/server/song_list` and
`GET /api/v1/server/folders` ([api.md](api.md)).

### Every day

| Command | Does |
| :--- | :--- |
| `./dmt3 up`, `./dmt3 down`, `./dmt3 restart` | Starts the server (getting its image first; `--no-build` to start the image as it is), stops it, restarts it |
| `./dmt3 image [--build \| --published]` | The server's image: the published one of this version, pulled when it is not here; `--build` builds this copy's and keeps using it once it is built, `--published` goes back. An image older than this copy (one kept from before an update) is never run: it says so, with these two |
| `./dmt3 ports [--game N] [--web N] [--admin N]` | The ports ([Ports](#ports)) |
| `./dmt3 invite` | The address players open, with its QR code |
| `./dmt3 layout [one \| split] [--database postgresql \| mariadb \| URL]` | How the server's services run, each container's state and the way to the other layout; `split` runs game, site and admin apart on a database server, a step at a time, `one` back ([The services apart](#the-services-apart)) |
| `./dmt3 cache [on \| off]` | The cache the server's services share, and whether the server's own check of it passes; `on` starts a Valkey beside the server (its password made and kept in `.env`), checked before it is kept, `off` takes it away ([A cache](#a-cache)) |
| `./dmt3 expose NAME [--admin-public]` | The site over HTTPS at NAME, with Caddy; the admin pages too, at `https://NAME:4731/`, only with `--admin-public`; with `--cert FILE --key FILE` the site's own certificate in place of an authority's ([Playing from outside your home](internet.md)) |
| `./dmt3 repair`, `./dmt3 remove [--delete-data]` | The image again and the container afresh, then `doctor`; removing the server, Caddy's volumes with the data ([Removing a server](#removing-a-server)) |
| `./dmt3 status` | The container's state, then `check`, then the site's address and the admin pages' (`./dmt3 up` says both too) |
| `./dmt3 logs [-f] [-n LINES]` | The server's log |
| `./dmt3 backup`, `./dmt3 backups`, `./dmt3 restore NAME` | The server's `--backup`, `--backups` and `--restore NAME` ([Backups](#backups)) |
| `./dmt3 copy-database URL [--replace]`, `./dmt3 database-state` | The server's `--copy-database` (the **Server** tab's Try the copy; `OPENDMT3_DB_PASSWORD` handed to the container by name) and `--database-state` ([Settings](#settings)) |
| `./dmt3 trust`, `./dmt3 trust-add FILE`, `./dmt3 trust-remove FINGERPRINT` | The server's `--trust`, `--trust-add` (the file from this PC, handed in on standard input) and `--trust-remove` ([Trusted authorities](#trusted-authorities)) |
| `./dmt3 sign-in COMMAND ...` | The server's `sign-in` ([Signing in through other services](#signing-in-through-other-services)); a client certificate's and its key's files (`tls_cert=@FILE`, `tls_key=@FILE`) from this PC, handed in on standard input |
| `./dmt3 add-player ID [--password P] [--dj NAME] [--admin]` | The server's `--add-player` ([Players](#players)) |
| `./dmt3 check` | The site and the admin pages answer `/health`, and the game's port takes a connection |
| `./dmt3 catalog [PATH] [--save FILE]` | Imports the song list from the client data in a folder or an archive, or from a song list ([The song list](#the-song-list); the folder kept mounted when not given); `--save` saves one instead |
| `./dmt3 doctor` | Docker, the server's image, the ports (each free, and each part's own) and the data folder, each problem with its fix |
| `git pull` (or the new release's source archive), then `./dmt3 up` | Updates the server: the new version's image, and the data stays ([Updating the server](#updating-the-server)) |

The commands that reach the database run the server's own command line ([Command line](#command-line)) in its
container: in the running one, or in a new one that goes away. The same with Docker Compose itself, from the copy of
the repository:

```sh
# the published image of this version, pulled when it is not here (compose.yaml has no recipe of its own):
docker compose up -d
# this copy's own image instead, built as opendmt3-server:local, never under the published name:
docker compose -f compose.yaml -f packaging/docker/build.yaml build
OPENDMT3_IMAGE=opendmt3-server:local docker compose up -d
# the first (owner's) account; its password is printed:
docker compose run --rm server --add-player BOSS --admin
# the song list, imported once from your own client data (a folder or an archive) or a song list:
docker compose run --rm -v /path/to/client/data:/game:ro server --catalog /game --setup-only
# the installer for the site's Download page:
docker compose cp opendmt3-launcher-0.7.1-windows-x64-installer.exe server:/data/downloads/
```

The data lives in a named volume (`opendmt3_data`), and the server runs as its own user, not root.

After an update the **Download** page hands out the installer it had until `./dmt3 setup --installer FILE` puts the new
one there ([Updating the server](#updating-the-server)); [Handing out updates](#handing-out-updates) has the files the
players' launchers update from.

## With Python

From a copy of this repository (a clone, or the release's source archive), with Python 3.10 or newer (on Debian and
Ubuntu, `python3-venv` too): for working on the server, or a machine no package is made for. Nothing installs
`opendmt3` itself. The song list is read once from your client data, before the first start (without it the site
shows song numbers):

```sh
git clone https://github.com/kanggu12/openDMT3.git
cd openDMT3
python3 -m venv .venv
.venv/bin/pip install starlette==0.47.3 jinja2==3.1.6 uvicorn==0.35.0 python-multipart==0.0.20 pillow==11.3.0 \
  cryptography==50.0.2 cffi==2.1.1 pycparser==2.23 \
  pg8000==1.31.5 scramp==1.4.17 asn1crypto==1.5.1 python-dateutil==2.9.0.post0 six==1.17.0 PyMySQL==1.2.3 \
  ldap3==2.9.1 pyasn1==0.6.5 PyJWT==2.15.1 redis==8.1.0 async-timeout==5.0.1
.venv/bin/python -m opendmt3.server --data data --catalog /path/to/your/client/data --setup-only
.venv/bin/python -m opendmt3.server --data data --host 0.0.0.0
```

On Debian and Ubuntu, `python3 -m venv` needs the `python3-venv` package. The `--catalog` line takes the client data
in a folder (or a folder above it), an archive holding it, or a song list the launcher saved, says each part in one
line, and exits; run it again for a new song list. To read an archive, the server needs 7-Zip on that PC: the one
`OPENDMT3_7ZIP` names, else the official 7-Zip's `7zz` (the only one that opens RAR5), else a `7z` or `7za` on the
PATH. Client data in a folder, or a song list, needs none.

Then open the admin pages at `http://127.0.0.1:4731/` on the server PC: while the server has no account, their
first-run page makes the first one, the owner's. On a server PC without a browser,
`.venv/bin/python -m opendmt3.server --data data --add-player BOSS --admin` makes it and prints its password (the
server's own program asks for it in the terminal: `opendmt3-server setup`). (In Docker, use `--add-player` as above:
there the admin pages never see a visit from the server PC.) Put
`opendmt3-launcher-0.7.1-windows-x64-installer.exe` in `data/downloads/`, under its own name, to hand it out. The
packages' commands run here too, as `.venv/bin/python -m opendmt3.server.standalone` (its data folder `./data`).

To update, see [Updating the server](#updating-the-server).

## Players

Accounts are made by the owner, on the admin pages' **Players** or with `--add-player ID` (`--password`, `--dj NAME`,
`--admin`). Each account has an ID and a password for the site and the launcher, a DJ name for the game, and a card
number the game logs in with. Send each player the site's address: its **Download** page hands the installer out with
the steps, and the launcher asks for the same address, ID and password.

Players change their own DJ name and password under **My account** (their name in the header), and make **API
tokens** there for programs of their own: each with a name and a scope (read only, or read and write), shown once,
listed with when it was made and last used, and revoked there ([api.md](api.md#named-tokens)).

- **A new password** (6 to 16 letters and digits) also gives the account a new card number and ends its old
  sign-ins; the launcher fetches the new card at the next PLAY, or asks its player to sign in again.
- **Move to a new card** (Security, beside the member card's number) gives the account a new card number and keeps
  its sign-ins: the launcher takes the new card at its next PLAY by itself and says so in its status line. The
  records, the DJ card and the MAX points stay.
- **Sign out** on either site, the players' or the admin pages, ends the account's sign-ins on both, in every
  browser; the launcher stays signed in.
  The launcher's own **Sign out** ends its sign-in on the server too, and only its own: a launcher signed in on
  another PC stays signed in.
- **A disabled account** cannot log in at the cabinet or on the site, and its plays leave the rankings.

## The players' site

| Page | Shows |
| :--- | :--- |
| **Home** | Your DJ and card (its level with the way to the next one), your crew or the crews' invites waiting for you, the cabinets and who plays on them, the newest records (plays that beat their player's best on a chart, with the gain), the first five DJs of the first mode, the latest plays (NEW marks a new best) |
| **Rankings** | Per mode, the total of each DJ's best scores on every chart, the average of their best 30, this week's total (from Monday, the server's clock), or this month's total with the first three of each of the 12 months before it; each song's first three on a pattern; every DJ by level, then the experience in it; the crews by their crew points, in all or this week |
| **Songs**, a song | The song list, filtered as you type, with each chart's level; a board per chart, with each play's rank, trophy and max combo |
| **Songs**, CLUB sets | CLUB's DJ sets with their pictures; a board per set, with the stages each DJ played |
| **CREW** | Your crew's page; in none, the invites waiting for you (accept or decline), making a crew, and the first crews |
| **CREW**, Missions | CREW CHALLENGE's sets as the game has them: each mission's stages, what it needs and what it earns, your best of it, and how far your crew is with this week's crew missions |
| A crew | Its emblem, crew points in all and this week, its places, members and leader; the three stages others race it by and its newest races; its leader invites DJs (found by name), takes an invite back, makes another member the leader, removes a member, renames the crew, picks its emblem and disbands it; a member leaves it |
| A DJ | Numbers, their place in each mode's ranking by total, the last 12 weeks, the modes, most played songs, best scores and recent plays with their rank, trophy, max combo and judgements, the missions cleared and the crew races won, their crew; a crew's leader asks a DJ in no crew to join theirs |
| **Download** | The installer (its size, when it was put there, its version), named after the server's address, with the address and the steps |
| **Licenses** | openDMT3's license, the parts the server and the launcher it hands out are made with, and the fonts the site serves, with their licenses |

## The admin pages

The admin pages are a site of their own, with their own sign-in (an account with admin rights), on their own port:

- **On the server PC, always**: `http://127.0.0.1:4731/`. Their first-run page, which makes the owner's account,
  answers this PC alone; the players' site sends a visit from this PC there.
- **From the other PCs of the network**, only when you open them: `./dmt3 setup --admin-network yes` (Docker, it keeps
  `ADMIN_BIND=0.0.0.0` in `.env`), `opendmt3-server setup --admin-host 0.0.0.0` (the server's own program; on Windows
  it asks to open their port in the firewall), or `--admin-host 0.0.0.0` on the server's command line. Then
  `http://<server>:4731/`.
- **From the internet**, only with `./dmt3 expose NAME --admin-public` (or `opendmt3-server expose NAME
  --admin-public` for the server's own program): `https://NAME:4731/` through Caddy, over HTTPS
  ([Playing from outside your home](internet.md#the-admin-pages)). Without it nothing of the admin pages is on the
  internet.
- **On Kubernetes**, inside the cluster: `kubectl port-forward` ([On Kubernetes](kubernetes.md#the-admin-pages)), or
  the site's port too with `admin.onPublicPort`.
- **In the launcher**: its own server's admin site, on this PC alone (`http://127.0.0.1:4731/`, or the next free port
  when that one is taken), which **Online**, **Admin pages** opens signed in.

Their port is `ADMIN_PORT` in `.env` (`./dmt3 ports --admin N`), `opendmt3-server setup --admin-port N`, or
`--admin-port` ([Ports](#ports)); `--admin-port 0` turns them off, and `--admin-on-site-port` serves them on the site's
port too, at `/admin/`, for a setup with one port for everything. Their old addresses on the site's port
(`http://<server>:4730/admin/...`) go on to them wherever the admin pages are within reach (from the server PC; from
any PC once they are open to the network, at the address that PC used and the admin port; at their public address
behind `--admin-public`), and are a page that is not there anywhere else. In Docker, where every visit comes from
Docker's gateway, a browser on the server PC is told apart by the name it opens the site by (`127.0.0.1`,
`localhost`): for this way and the footer's link alone, never for a sign-in.

The players' site and the admin pages keep their sign-ins apart: signing in to one never signs in to the other. For a
signed-in admin, the players' site's footer has **Admin pages** wherever they are within that browser's reach. The API
answers on both ports with the same tokens.

Their frame is the server's control room: the pages across the band, and under it on every page the rail with the
game server's state (its port, the cabinets connected, the launchers heard, maintenance, how long it has run, the
players' address). The pages, each in full with what it keeps on disk in [admin.md](admin.md):

| Page | Does |
| :--- | :--- |
| **Status** | What to look at, who is here and the numbers, the machine's resources, what takes the disk, when players play, the song list's card, the notice, maintenance |
| **Players** | Makes an account, with a message to send the player; a new password, the DJ name, admin rights, disable, reset plays, delete; reset every play; every account as CSV |
| **Crews** | Every crew by its points, found by name; a crew's members, invites, settings (name, members limit) beside its emblem, crew points with an admin's change and their ledger a page at a time, changes, and disbanding it |
| **Crews**, Missions | Every set of CREW CHALLENGE's missions, shown in the game or hidden with a switch; sets of your own, for good or for some days, made mission by mission or copied from the server's |
| **Connected** | Every cabinet seen (named here) and who plays on it now, and every launcher heard since the server started |
| **Song list** | Found on the server PC, another folder, upload a song list |
| **Backups** | Make, upload, download, restore, delete |
| **Logs** | Changes and the game's recent messages; every play, filtered by player, days and title, 50 a page, as CSV; every request the site answered |
| **Server** | The server itself, and a restart, a stop or its removal, asked of what started it (its commands where the pages cannot ask) |

- **Sign-in and language.** Every page of both sites asks for a sign-in, in English or Korean (the browser's language
  until the visitor picks one), except the sign-in pages and **Licenses**; the admin pages let in an account with admin rights alone.
- **Long lists** show their first rows and say how many there are: a board or a ranking its first 100, a DJ's best
  scores their first 20.
- **The notice** set on **Status** (one line, up to 200 characters) shows at the top of every page of the players'
  site; it is kept in `data/notice.json`.
- **Start maintenance** on **Status** makes the game server refuse every card login (the game shows a failed
  membership authentication and goes back to its card screen) until **End maintenance**: cabinets online stay
  connected, a game being played keeps its results, every page of the players' site says so beside the notice, and
  the admin pages' rail shows it in pink. It is kept in `data/maintenance.json`.
- **The last enabled admin** keeps the rights and stays enabled: no admin can take them away.
- **Reset plays** on **Players** clears one player's cleared stages, or every player's: the rankings, the songs'
  boards and the DJ pages start again, while accounts, DJ cards and settings stay. It asks first, backs the database
  up before anything goes (a backup of the kind "Before a reset"), and the change log says how many plays went.
- **`/health`** answers 503 with a reason while the database cannot be opened or written, which is what Docker's
  health check reads.
- **The API.** Every page and every action of both sites has its twin in the API ([api.md](api.md)): what they
  show can be read, and what they do can be done, by a program. The owner's first account, made on the server PC's
  own page, has its twin on the command line: `--add-player ID --admin`.

## DJ cards and the song select

When a player logs in at the cabinet, the server sends what the game shows of them:

- **The DJ card**: a level, an icon, a plate with a plate pattern over it, and a comment. Players choose the icon,
  the plate, the plate pattern and the comment under **My account**, **DJ card**, from the pictures in your game
  files (the song list holds them; without them, every DJ card keeps the basic icon and plate). The level comes from
  the stages the player cleared, each by its pattern and rank, by the game's own tables.
- **The note skin**: one of the game's looks for the notes and the light of a hit, chosen with the card, from the
  pictures in your game files too.
- **The song select's records**: for the chart under the cursor, the player's own best score (MY RECORD), max combo
  and trophy, and the server's first place with its DJ (BEST RECORD).

Guests (NO ID CARD) see neither. The game shows a new choice from the player's next login.

## Crews

Players make crews on the site, under **CREW**: one crew a player, its name up to 10 characters the game can show (no
two crews of one name in any letter case), up to 30 members unless an admin sets 1 to 100. The one who makes a crew
leads it: the leader invites players, and a player joins on an invite (it waits seven days; declining one keeps that
crew from asking again for seven days); the leader hands the crew over before leaving it.

The game shows a player's crew at the cabinet: its name and emblem on the song select and beside the notes, its points
with a session's result. A crew earns crew points from its members' sessions, as the game counts them: once a card login,
at the session's end, by the mode and by the crew's place. For a player who joined a crew after the card login the server
counts the mode's bonus by the game's own table (the song list holds it). A member's points stay with the crew when they
leave or are removed; disbanding a crew takes its members, invites and points with it; resetting plays takes the points
those plays earned. The crews' emblems are the game's own pictures, from your game files. Each crew's page and the crews'
ranking (**Rankings**, **Crews**) show them.

## Crew races and missions

The game's two other modes for a crew, CREW RACE and CREW CHALLENGE, play on openDMT3's server as they did online. Both
need a song list this version read or saved, for the speeds of POP's charts; without one the game says there is
nothing to play, and everything else works.

**CREW RACE.** A player races three stages another DJ played, note by note. Nobody sets a course up: a player's own best
POP session of three cleared stages is their course, also of the sessions played before this version. **CREW MATCH** lists
the server's other crews, each by its best member's course; while there are fewer than twenty, the crews your client data
brings for the mode fill the list up, so there is something to race on a server's first day. **MEMBER MATCH** lists the
members of your own crew who have a course. A crew's page shows its course and its newest races, won and lost.

**CREW CHALLENGE.** Missions are three stages of POP with something to reach: a score, a max combo, so many MAX, no more
than so many MISS, an ALL COMBO. A first clear earns MAX points, for the player and for the crew, and each one after it a
few more. In a set the game opens the missions one after another: clear the first to play the second. The server makes its
sets from your song list:

- **Challenges** that stay, seven sets from easy to hard.
- **This week's**, three missions that are new every Monday.
- **Crew missions**, three a week that several members of a crew clear, each in their own time. For each one the crew
  finishes, all its members earn 10 per cent more MAX points until Monday.

An admin hides any of them, and makes sets of their own, on the admin site (**Crews**, **Missions**:
[admin.md](admin.md#missions)). What the players cleared is on **CREW**, **Missions**, and on each DJ's page.

A cabinet that is online gets a new crew or mission at the next card login. One whose lists hold something that changed or
is over is let go after ten minutes without play: the game is back online by itself a few seconds later, with the new
ones.

## The data folder

Everything a server keeps is in its data folder:

| Way | The data folder |
| :--- | :--- |
| In the launcher | `%AppData%\openDMT3\server` on that PC |
| On Windows | `data` beside `opendmt3-server.exe`; after the one-line install, `%LOCALAPPDATA%\Programs\opendmt3-server\data` |
| On Linux or macOS | `data` beside the program; after the one-line install, `~/.local/share/opendmt3-server/data` |
| With Docker | The volume `opendmt3_data`; with a database beside the server, the volume `opendmt3_postgresql` or `opendmt3_mariadb` too |
| With Python | The folder `--data` names (`data` where the server starts) |
| On Kubernetes | The chart's volume, `dmt3-opendmt3-data` for a release named `dmt3` |

In it: the database, `openDMT3.sqlite`, with its backups in `backups/`; the logs in `logs/`; the song list with its
jackets and DJ cards; the players' pictures; the installer the **Download** page hands out, in `downloads/`, and the
launcher's updates in `updates/` when you hand them out; `web.secret`, which signs the sign-ins; and the notice and
maintenance ([What the pages keep on disk](admin.md#what-the-pages-keep-on-disk)). The server's own program keeps its
settings there too; Docker keeps them in `.env` beside `compose.yaml`. The user the server runs as writes the folder:
when it may not (a folder from the host given to a container, owned by another user), the start stops in one line
that names it and how to give it to that user (in a container, its user's numbers for `chown -R`).

To move a server to another PC, take its database with it: download a backup on the old server's **Backups**, upload it
on the new one's and restore it ([Backups](#backups)). It holds the accounts with their cards, and the plays. Read the
song list again on the new server; the players' pictures stay in the old data folder.

## Settings

Each of the server's settings has one value, taken from the first of these that gives one:

1. the command line (`python -m opendmt3.server --port 4726`);
2. the environment (`OPENDMT3_GAME_PORT=4726`: compose's `.env`, the Helm chart's values, a service manager's); a
   secret also as a file its `..._FILE` variable names (`OPENDMT3_DB_PASSWORD_FILE=/run/secrets/db`), which wins over
   the plain variable;
3. the data folder's `settings.json`, and `secrets.json` for the secrets, both readable by their owner alone: what
   `opendmt3-server setup` and `expose` keep, and what the admin's **Server** tab and `PATCH /api/v1/server/settings`
   change;
4. its default.

The **Server** tab shows the settings as four tiles: **Data** (the database and the data folder), **Network** (the
ports the server listens on and who reaches them), **Monitoring** (the metrics) and **Trust** (the authorities the
server's encrypted connections trust). Each says what is in use in a sentence with two facts, its rows of facts behind
**Details**, and one key that changes it; a change opens in a sheet at the window's right edge, a question a step,
with Back and the step's own key, and the checks a step needs run by themselves.

A setting the command line or the environment gives is fixed there: the **Server** tab shows it with the flag or the
variable that sets it and nothing to change, and the API refuses a change of it (`409 fixed`). A secret (a password, a
token, the chat webhook's address) is never shown or answered back, only whether it is set, and never written to a log;
the files hold it, never the database, so no backup has it. Most settings take effect when the server starts again:
the tab shows the value it runs with and the one the next start takes, side by side, until then.

`GET /api/v1/server/settings` gives every setting with where its value comes from ([api.md](api.md)).

To move the server's data from its SQLite file to a PostgreSQL, MySQL or MariaDB server, in the **Server** tab:
**Move the database**, then a step at a time: the kind of server; where it is (its address and port, the database,
the user and the password; the encryption under Advanced, or a whole address pasted); its checks (the server
reached, the encryption, the sign-in, a table made, what it holds, its version), with the authority's file to drop
when its certificate is signed by one this server does not trust yet; the copy's try: a backup of the database (kept
in the Backups list), every row put into the server database and counted on both sides, then none of it kept, so you
see that it works and what it holds; what will happen; **Move at the next start**. Then restart the server. The start that switches makes the copy for good before it serves anything, so a play made after
the try is copied too; then it runs on the server database, and the SQLite file stays as it was. A database started
beside the server in the same `docker compose up` is waited for, 90 seconds at most. When that copy
fails (the server database does not answer, or holds openDMT3's data and **Replace what it holds at the switch** was
not ticked), the server starts on the SQLite file and the **Server** tab says why in the page's language, with the
one step: tick the replace in the flow, or, where the environment names the database, run the command it shows
(`./dmt3 copy-database URL --replace` and the like) and restart; the next start tries again.
`POST /api/v1/server/settings/copy` is the try's twin ([api.md](api.md)), and on the command line
`--copy-database URL [--replace]` (the same try, its counts printed); `--database-state` says where the server serves
from, what the next start opens and why the last one did not switch.

## A database server

The server keeps its data in the data folder's SQLite file until it is moved ([Settings](#settings)). A database
server takes it from there: PostgreSQL 13 or newer, MySQL 8.0.23 or newer, MariaDB 10.6 or newer (Ubuntu 22.04's
own; before 10.8 it keeps an index's descending column ascending, and the rankings read it backwards). An older one
is refused at the start in one line, with the version it needs. Every release is tried from a clean server of each of
these, and of the newest, case by case ([testing.md](testing.md)).

A start waits up to 90 seconds for a database server that does not answer yet (one started beside it, still making
its files), asking again every 2 seconds and saying so once in its log. At its first start on a database server, the
server makes what it needs:

- The database the address names, when it is not there and the account may make one (PostgreSQL's `CREATEDB`, or
  MySQL's and MariaDB's `CREATE` on that name): in UTF-8, the account its owner. When the account may not, the start
  stops with one line that says what is missing and the one command the server's admin runs to make it; start the
  server again after it.
- Its tables, beside those another program keeps in the same database. An account that may not make tables, or may not
  connect to the database, is said the same way: the right it needs and the command that gives it.
- A database in another encoding than UTF-8 (PostgreSQL's `LATIN1`) is left as it is: the line says how to make one in
  UTF-8 to name instead. MySQL's and MariaDB's own defaults (latin1, a language's collation) do not matter: the
  tables say their own.

A first start cut short (the server stopped, the database lost for a moment) finishes at the next start, from where
it was; nothing is made twice. The **Server** tab's checks say each of these before a move, in the same words.

Once the server runs on a database server, how it reaches it may change at any time (**Change the connection** in the
**Server** tab, or the environment): another account, another password, the encryption, the connections it keeps. To
move that database elsewhere, stop the server, move the data with the database's own tools (`pg_dump` and `pg_restore`,
`mysqldump`), give the server the new address and start it: it opens a database that holds its data and says how many
rows it found. One with none is refused at the start, with the address the data is at, so a mistyped name never starts
a server with no players. To go back to the SQLite file, download a backup in **Backups**, start a server on a new data
folder and restore it there.

## A cache

The services can share a cache: Redis 6.2 or later, or Valkey 7.2 or later, at one address (Cluster and Sentinel are out
of scope: put a single endpoint, a proxy, in front of them). None is needed, and none is the fastest as openDMT3 runs
today ([what a cache is worth](#what-a-cache-is-worth)); the database stays the record of everything with a cache too,
each write made there first. The admin pages' **Server** tab sets one on the Data tile's Details (Cache): what to use,
its address and its account, then a check that must pass before anything is kept (it answers, signs in, is a release
openDMT3 takes, writes, reads and deletes its keys, passes events on; a user without the rights gets the ACL command its
admin runs). The deployment's way: `OPENDMT3_CACHE=redis://HOST:6379/0` (`rediss://` with TLS, its certificate checked
against the trusted authorities; `?tls=on` encrypts without the check), the password apart in `OPENDMT3_CACHE_PASSWORD`
(or `OPENDMT3_CACHE_PASSWORD_FILE`), an ACL user in the address. `GET /api/v1/server/cache` says how it answers and
`POST /api/v1/server/cache/test` checks one ([api.md](api.md)). The server's image and its packages carry the driver
(redis-py), and [With Python](#with-python) installs it with the rest; the launcher's own server, one process, has none.
On Kubernetes the chart runs a Valkey of its own beside the server, or names yours
([kubernetes.md](kubernetes.md#a-cache)).

With Docker Compose, one command puts a Valkey beside the server, with either layout:

    ./dmt3 cache on

1. Valkey in a container of its own (`packaging/docker/valkey.yaml`), its password made here, nothing of it saved on
   a disk, published nowhere;
2. the server's own checks of it (`--cache-check`, the sheet's: it answers, signs in, is a release openDMT3 takes,
   writes, reads and deletes its keys, passes events on);
3. kept in `.env` (`CACHE_BESIDE`, `CACHE_URL`, `CACHE_PASSWORD`; the file its owner's alone), and the server's
   services started again told of it, the running server's check made again.

A step that does not pass says why with the next step and leaves the server as it was, without a cache. From then on
every `./dmt3` command takes the Valkey with the server; `./dmt3 cache` says whether it answers, `./dmt3 cache off`
takes it away. The admin pages' Server tab gives either command under the Data tile's Details, and shows the
cache `./dmt3 cache on` set as the deployment's, fixed there; a cache of yours is set from its sheet as before.

A cache that is away, slow or restarted never stops the server: a call waits 0.2 s at most, and after the first that
fails every read is made from the database until the cache answers the server's own ask again (every 5 s while it is
away, every 15 s else); the Data tile says so in plain words, the log says it once, and `opendmt3_cache_up` and
`opendmt3_cache_requests_total` count it. One that answers but refuses writes is read on, and the Data tile says why: a
full one needs more memory or `maxmemory-policy allkeys-lru`, a replica is the wrong address. Every key is under the
database's own prefix (`opendmt3:<number>:`), so two servers can share one cache, and goes after 300 s at most.

What the services apart share through it today: the site's lists made from everyone's plays (the rankings, the songs and
their boards, Home's), each kept 300 s under the state of the database it was made in (its newest play and its count of
changes, which every change, a reset and a restore move on). One process puts none there: it keeps its lists itself, and
its count of changes is its own, from 0 at each start, so a list kept under it could come back after changes it does not
show.

### What a cache is worth

Measured ([testing.md](testing.md#the-services-apart-their-faults-and-a-cache)): with one process a service, as `layout
split` runs them and the chart too (one replica each), the site keeps the lists it makes itself, so under a crowd of
cabinets and visitors the cache had none to give in 3,763 asks, and the pages' 95th percentile came 5 to 27 ms later
with it, their medians the same. No cache, the default, is the fastest there, as with one process. A cache pays after
the site service starts again, which reads the lists of the state it finds instead of making them (each 80 to 400 ms of
the database's time on a long history), and with several processes of one service, each list then made once for all of
them; those come later, with the sign-in pages' counts and limits and the events that tell the services to read a change
at once shared through it. The Server tab's Cache row and `./dmt3 cache` say it in short.

## The services apart

One process runs every part of the server, and stays the simple way. On a database server the parts can also run
apart, each in a process (a container, a pod) of its own, so the cabinets' game and the site never share a process
and one restarts without the other:

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/services-dark.svg">
    <img alt="The server as one process, and its services apart. One process, the usual way, answers the cabinets on port 4725, the site and its API on port 4730 and the admin pages on port 4731, its data in one SQLite file or on a database server. Apart, game, site and admin are each a container or a pod of its own with its port, on one database, a PostgreSQL, MySQL or MariaDB, with one data folder for the three (the song list, the pictures, the backups) and, if you want one, a Redis or Valkey that the site's lists go through. With Docker Compose, ./dmt3 layout split moves the data and takes them apart, and ./dmt3 layout one goes back to one process on the same database." src="images/services-light.svg" width="100%">
  </picture>
</p>

| Service | `--role` | Listens | Runs |
|---|---|---|---|
| game | `game` | the game's port (4725) | the cabinets' links, their results and their spool |
| site | `site` | the site's port (4730) | the players' pages, the API, the downloads and the launcher's updates |
| admin | `admin` | the admin pages' port (4731) | the admin pages, the jobs, the daily backup |

Each takes its role from `--role` or `OPENDMT3_ROLE`, and each has its own operations port for its health and its
metrics ([Health and metrics](#health-and-metrics)). They need a database server they all reach ([A database
server](#a-database-server)) and the one data folder (the song list, the pictures, the backups, the signing secret).
The admin pages' **Server** tab says which layout runs on its Network tile (one process, or apart with each
service's lamp) and, under its Details, the command to the other (`GET /api/v1/server/services` says the same).

With Docker Compose, one command moves a server apart, a step at a time:

    ./dmt3 layout split

1. the database server: the one the data is in already (after `./dmt3 layout one`, or one the **Server** tab moved it
   to); else a PostgreSQL in a container beside the server (`--database mariadb` for MariaDB), its password made and
   kept in `.env`, which becomes its owner's alone; or `--database URL` for a server you run (its password in
   `OPENDMT3_DB_PASSWORD`);
2. the data moved into it by the server's own switch (`--switch-only`), the one process stopped meanwhile: the
   rows counted on both sides, a backup of the SQLite file kept;
3. game, site and admin, each a container of its own (`compose.split.yaml`), on the same ports;
4. each waited for until its health check passes.

A step that does not finish says why with the next step and leaves the server as it was: `.env` back, the one
process started again, or, once the data has moved, one process on the database it is in. Ctrl-C and a lost SSH session
do the same. From then on every `./dmt3` command acts on the layout `.env` keeps (`LAYOUT=split`): `up`,
`down`, `restart`, `status` and `logs` on the three, the data's commands (`backup`, `restore`, `add-player`,
`sign-in`, ...) in the admin service. `./dmt3 layout` says how they run; `./dmt3 layout one` goes back to one process
on the same database. After `./dmt3 down` the data's commands and `./dmt3 remove --delete-data` start the database
beside the server for themselves and stop it again. `./dmt3 expose` (Caddy beside the one process) is for one process: apart, put a proxy of your
own in front of the site's port.

By hand: `.env` names the database server to both layouts (`DATABASE_URL`, `DB_PASSWORD`; the heads of
`packaging/docker/postgres.yaml` and `mariadb.yaml` say what each needs). The one process stops, the database starts, the
data moves, and the three take the one process's place:

    docker compose stop server
    docker compose -f compose.yaml -f packaging/docker/postgres.yaml up -d --wait db
    docker compose -f compose.yaml -f packaging/docker/postgres.yaml run --rm server --switch-only
    docker compose -f compose.split.yaml -f packaging/docker/postgres.yaml up -d --remove-orphans

A split on SQLite, or with data left in the SQLite file, is refused in one line with that next step. Started at the
same moment on an empty database, one service makes the tables and the others wait for them. The first account, with
the same files as `up` (they name the database; a command naming another is refused):

    docker compose -f compose.split.yaml -f packaging/docker/postgres.yaml run --rm admin --add-player BOSS --admin

On Kubernetes, the chart's `layout: split` with `database.url` or `database.existingSecret` (one claim the three
mount: a ReadWriteMany class, else the chart keeps the pods on one node). A release that served from SQLite moves in
two upgrades: first `database.url` with `layout: all` (its start moves the data), then `layout: split`
([kubernetes.md](kubernetes.md)).

The services meet in the database: each writes its row of presence every 10 seconds (the game's with its links and
the messages it kept), so the admin service's **Server** tab shows each service with its lamp on the Network tile and
its pages show the game service's cabinets; a change to the players moves a count every service reads its lists by,
and the launchers heard are kept there. No service calls another. What a split does not share yet, each with when it
does:

- The maintenance switch and the notice are files in the data folder: on a ReadWriteMany network volume a change can
  take a few seconds to reach the other services (the file system's cache of a file's times). They move into the
  database if that ever matters.
- The sign-in pages' counts of wrong passwords and the game's limits per address are each process's: right with one
  process of each service; several site or game processes (and the game's count of plays for its lists) need them in
  the database, which comes with several of them.
- The admin service's Logs tab shows its own requests; the site's are in `logs/requests.site.log` of the data folder.

## Signing in through other services

Beside its own accounts, a server signs people in through **OpenID Connect providers** (Keycloak, Authentik, Entra
ID, Zitadel and the like) and **LDAP directories** (Active Directory, Samba AD, OpenLDAP, 389 DS, FreeIPA): the
admin's **Sign-in** tab, `/api/v1/server/sign_in` ([api.md](api.md)) and `sign-in` on the command line (`opendmt3-server
sign-in`, `./dmt3 sign-in`, `python -m opendmt3.server sign-in`). Each
provider has a key (`keycloak`, `corp-ad`), a kind, the doors it serves (the players' site, the admin site, the
launcher) and how it lets new people in: not at all (only accounts linked to it), by an admin's invitation, at their
first sign-in, or at their first sign-in and then held until an admin lets them in. The server's own accounts stay as
they are, the owner's first account always among them.

On the Sign-in tab, **Add a sign-in service** asks a question a step in a sheet at the window's edge: what people sign
in with (OpenID Connect, Active Directory, an LDAP directory), how this server reaches it, then a check of it that
must pass before anything is kept (a name not found, a port that turns connections away, a certificate no trusted
authority signed, a service account refused: each said with what to do, an authority's file taken on the spot), who
gets an account, and its name and places. Each part of a provider is changed the same way from its page, its
connection checked again before it is kept.

A person of a provider is tied to an account by the provider and the person's own ID there (an OpenID Connect
`sub`, a directory's `objectGUID` or `entryUUID`), never by a name or an e-mail address. A new person gets an ID made
from their name there (8 letters and digits, numbered when taken: `ALEXANDR`, then `ALEXAND2`) and a DJ name, which
their first sign-in's page lets them keep or change (at a directory's form the account is made at once).
An account a provider made lives by that provider: a person removed or disabled there, or out of every group the
server takes, is blocked here (a disable with the provider's name on it, never an admin's ban: their sign-ins and
tokens end and their card is replaced) within one standing check, and let back in by the next one once the provider
has them again. A provider's admin groups can give the admin pages too.

**An OpenID Connect provider** needs a client for this server: its redirect address is
`https://<the site's address>/signin/oidc/<key>/back` (and the admin site's, when it serves the admin door), its
back-channel logout address `.../signin/oidc/<key>/logout`; the Sign-in tab shows both. Its fields are the issuer
(as the provider names itself), the client ID and secret (none for a public client: PKCE alone), the scopes, the claim
the groups come in, required groups and admin groups. With `standing` `offline` (the default), the server keeps each
person's offline refresh token, sealed with a key made from its own secret, and renews it at each check. Keycloak
gives one to people with its `offline_access` role (a realm's default); a person without it signs in all the same,
their standing then read at their next sign-in.

**A directory** needs its addresses (`ldaps://dc1.corp.example` for LDAPS, `ldap://dc1.corp.example` for StartTLS,
several tried in order), a service account and its password, and the base its people are under. The form at each door
it serves then takes its people's names there (`alice`, `alice@corp.example`, `CORP\alice`) and their directory
password. The directory is asked at most 3 times in 30 minutes for one person's wrong passwords, below Active
Directory's lockout, so guesses sent to this server never lock anyone out of their company account. A person whose
directory asks for a new password first (a new account's, or an expired one), or has them locked or turned off, is
told so after the right password. Groups need no setting: Active Directory's nested ones, an OpenLDAP's `memberOf`
when its overlay writes it, and otherwise the groups that list the person (`groupOfNames`, `groupOfUniqueNames`,
`posixGroup`).

Tested with Keycloak 24, 25 and 26 (24.0.5, 25.0.6 and 26.8.2), OpenLDAP 2.6 (2.6.10) with and without its `memberOf`
overlay, and Samba 4.22 as an Active Directory domain controller, each from a new server's first start: the first
provider added and checked, each way of letting new people in, and the launcher's first sign-in
([tests/e2e/auth](../tests/e2e/auth/run.sh)). An OpenID Connect provider is used when its discovery lists the code flow
with PKCE (`S256`) and one of the ID token signatures RS256, RS384, RS512, PS256, PS384, PS512, ES256, ES384, ES512 or
EdDSA; a directory when it speaks LDAP v3 over LDAPS or StartTLS.

The environment can give providers too (on Kubernetes the chart's `signIn` values, [On
Kubernetes](kubernetes.md#signing-in-through-other-services)): `OPENDMT3_SIGNIN_PROVIDERS` names
them in their order, and each field is `OPENDMT3_SIGNIN_<KEY>_<FIELD>` (the key in capitals, dashes as underscores:
`OPENDMT3_SIGNIN_CORP_AD_URLS`), a secret and a client certificate also as `..._FILE`. What the environment gives is
fixed on the tab, as every setting is. `sign-in export` prints a data folder's providers in this form, a secret's
variable named but never its value.

Each provider's TLS is every connection's ([Trusted authorities](#trusted-authorities)), under its page's **More**:
`verify` (the default) checks its certificate against the system's authorities, the server's trusted ones and its
own authority's file when it names one (`tls_ca`: a company's own CA); `on` takes the certificate as it comes;
`prefer` is StartTLS on an `ldap://` address when the directory offers it; `off` is a directory's plain LDAP, where it
takes passwords as they are (never an `ldaps://` or `https://` address). A provider that asks for a client
certificate gets one pasted there with its key (`OPENDMT3_SIGNIN_<KEY>_TLS_CERT` and `_TLS_KEY`, each with a `_FILE`
twin). Its Connection row says what it checks the certificate against and whether it sends one, and why its last
connection failed: an authority the server does not trust, an expired certificate, one for another name, a client
certificate asked for. A change to the trusted authorities or to its own file takes effect at once.

The launcher signs in through any of them in the browser (**Sign in in the browser**: it opens the site's page and
gets its card back through this PC's loopback address) or on another device (**Sign in on another device**: a phone
or a PC opens the address it shows, or its QR code, and types its code); the old launchers' ID and password work for a
directory's people.

## Backups

The server backs its database up once a day into `data/backups/` and keeps a week of them. The admin pages'
**Backups** backs up now, downloads a backup, and puts the database back to one; the current database is backed up
first, so a restore can be undone. From the command line: `--backup`, `--backups` and `--restore NAME`.

**Upload a backup** on the same page brings a database file from elsewhere (a backup downloaded from another server,
or the `openDMT3.sqlite` of a server that is stopped), up to 256 MB. It is written into `data/backups/` as it comes and
checked before it is kept: an SQLite file whose integrity check passes, with this project's tables, at a version this
server opens. It then joins the list as **Uploaded**, to restore as any other; a file that is none of these is refused
with the reason, and nothing of it stays. The API takes the file as the body of `POST /api/v1/backups/upload`
([api.md](api.md)). Each kind of backup keeps its newest seven.

## Updating the server

A release changes the server and the launcher together; the data folder stays as it is, and a newer server takes an
older database forward on its first start (a copy of it is kept first).

- **With Docker**: `git pull` in the clone (or unpack the new release's source archive and copy the old folder's
  `.env` into it: the address and the client data kept at setup; the data itself is in Docker's volume, which the new
  folder uses as it is); then `./dmt3 up`: the new version's image is pulled (or built, with `--build`), and the data
  stays. Then
  `./dmt3 setup --installer FILE` with the release's `opendmt3-launcher-0.7.1-windows-x64-installer.exe`, so the
  **Download** page hands out the new launcher.
- **With Python**: stop the server, `git pull` in the copy of the repository (or unpack the new source archive and move
  the `data` folder into it, with a new `.venv` made there by the `venv` line: a virtual environment does not move),
  run the `pip install` line again, and start the server again. Put the new
  `opendmt3-launcher-0.7.1-windows-x64-installer.exe` in `data/downloads/`: of the installers there, the newest
  version is handed out.
- **On Windows, Linux or macOS**: stop the server, unpack the new package into a new folder beside the old one, move
  the `data` folder into it, and start the new `opendmt3-server`. It puts the new launcher's installer beside the old
  one in the data folder's `downloads`, and the **Download** page hands out the newest.
- **The one-line install**: the new release's line; it stops and starts the server itself.
- **In the launcher**: the launcher's own update (**Launcher**, **Check for updates**) updates its server too.

The players' launchers update themselves: from the project's releases, or from this server when it hands the updates
out (below).

## Handing out updates

Put a release's update files, from its page in the [releases](https://github.com/kanggu12/openDMT3/releases), into
`data/updates/`: `releases.win.json`, each `.nupkg` (the whole package, and the delta package from the previous
release when there is one, which is all a launcher of that version downloads) and each `.nupkg.sig` beside it (the
delta package's as well: a launcher checks a delta by its own `.sig` before it uses it). Launchers playing on this
server then update from it (**Launcher**, **Check for updates**), whatever address they were built with.

A launcher puts in only a package whose `.sig` is the openDMT3 project's signature of it, so the server hands out the
project's releases as they are and nothing else. Only those three kinds of file are handed out of the folder: the
feed, the packages and their signatures, by their plain names.

## A line in your chat

`--webhook URL` (or `OPENDMT3_WEBHOOK`) posts a line to a Discord or Slack webhook whenever someone takes a chart's
first place from another player. In Docker, add `OPENDMT3_WEBHOOK: URL` under the service's `environment:` in
`compose.yaml`.

## Ports

The game connects on TCP 4725 and speaks its own protocol there, the server first; the players' site and the
launcher's API share 4730; the admin pages have 4731, on the server PC alone unless you open them. The launcher asks
the site for the game's port, so players type only the site's address. Other ports are set once, and every part uses
them:

- **Docker**: `./dmt3 ports --game 5725 --web 8080 --admin 8731` (or `./dmt3 setup --game-port 5725 --web-port 8080`)
  keeps them in `.env` as `GAME_PORT`, `WEB_PORT` and `ADMIN_PORT`; `compose.yaml` publishes them, each on the same
  number the server listens on inside (the admin pages' on `127.0.0.1` alone, or every address with
  `ADMIN_BIND=0.0.0.0`), and a running server starts again on them. Two parts never share one, Caddy's ports while
  the site is exposed among them. A server set up before the admin pages had a port, with its site's or game's port
  on 4731, gives the admin pages the next free port at its first `./dmt3 up` and says so once; `./dmt3 doctor` names
  any port two parts share.
- **On Windows and with Python**: `opendmt3-server setup --game-port 5725 --web-port 8080 --admin-port 8731`, then a
  restart.
- **On Kubernetes**: `game.service.port` (or `game.service.nodePort`), which the server then listens on too;
  `admin.service.port` for the admin pages' Service.
- **Python by hand**: `--port`, `--web-port` and `--admin-port` (or `OPENDMT3_GAME_PORT`, `OPENDMT3_WEB_PORT` and
  `OPENDMT3_ADMIN_PORT`).

The players' address moves with the site's port: an address setup kept on the old port (`http://192.168.0.5:4730/`)
is kept on the new one, so the invite and its QR code, the start banner, `status`, the message to send a player and
`GET /api/v1/server/invite` all say where the site is now. An address through a proxy (`https://...`) stays as it
was given.

The operations port, 4729, is for what watches the server: its health checks and its metrics. It listens on the
server PC alone (`--ops-host 127.0.0.1`), no firewall rule is made for it and no compose file publishes it.

## Health and metrics

The operations port answers three addresses, with no sign-in for the first two:

| Address | Answer |
| :--- | :--- |
| `/health/live` | `200` while the server runs. The database is not asked, so a database that is away never makes an orchestrator restart the server and drop its cabinets |
| `/health/ready` | `200` when the database answers at the server's version and the game's port listens; else `503` with the reason in one line |
| `/metrics` | With `--metrics` (`OPENDMT3_METRICS=1`, or **Turn on** in the admin's **Server** tab, from the next start): the server's metrics in Prometheus's text format. With `OPENDMT3_METRICS_TOKEN` set, only with `Authorization: Bearer <token>`. Without `--metrics`: `404` |

The metrics are named `opendmt3_...`, in seconds and bytes: the build (`opendmt3_build_info`, with the version, the
service (`all` for one process; `game`, `site` or `admin` apart) and the database's kind), the game's links and the
addresses they come from now, the game's database work waiting, card logins by their result (`ok`, `unknown`,
`retired`, `disabled`, `maintenance`) and how long they took, the stages kept by the game's mode and those not kept by
why, the results waiting in the spool and those written from it, the site's requests by service, route, method and
status class with their times, the cache's (`opendmt3_cache_up`, its calls by kind and result `ok`, `error`,
`refused` by a cache that answers or `skipped` while it is away, and their times), and the process's CPU, memory and start time (its memory on Linux and
Windows: the resident set, the working set). A route is its template (`/dj/{player:int}`), never a player's number or
an address. Apart, each service has its own operations port and its own metrics: scrape the three.

```bash
curl http://127.0.0.1:4729/health/ready
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:4729/metrics
```

`deploy/grafana/opendmt3.json` is a Grafana dashboard of them, with the processes of each service and whether the
cache answers for each. In Docker the operations port is on the container's every address and published nowhere: a
Prometheus beside it on compose's network reads `server:4729` (apart, `game:4729`, `site:4729` and `admin:4729`). On
Kubernetes the chart's probes ask it ([kubernetes.md](kubernetes.md#metrics)).

`--ops-port 0` turns the port off. When another program holds it, or the site or the game was moved onto it, the
server starts without it and says so once. The site's own `/health` on its port stays as it was (Docker's health
check and `./dmt3` ask it).

## Trusted authorities

Every TLS connection the server opens (to a database server now; to sign-in providers, Redis and webhooks through
the same rule) trusts the system's certificate authorities, and with `verify` also the server's own trusted
authorities: an internal CA's, say. The admin's **Server** tab lists them, each with its subject, who issued it, when
it stops being valid (its lamp turns amber in its last 30 days) and its SHA-256 fingerprint. **Add** takes a PEM
certificate pasted or as a file, checked first: a certificate authority (not a server's own certificate), valid now.
Each one added there is removed in its row. They are kept in the data folder's `certs/`, never in the database. An
authority whose serial number is 0 or below (a Samba domain controller's own makes one; RFC 5280 does not allow it)
is taken, since connections verify with it today, and its row says so in amber with the next step: later versions
of the library that reads certificates will not read it, so replace it with your organisation's authority.

The deployment may give them too, fixed there: `OPENDMT3_TRUST_CA` (the PEM text, one certificate or several) or
`OPENDMT3_TRUST_CA_FILE` (a file of them: a Docker or Kubernetes secret mounted). A connection's own authority file
(`OPENDMT3_DB_TLS_CA` for the database, a sign-in provider's `tls_ca`) still works, and the tab shows it beside them.

The database's TLS is `off`, `prefer` (TLS when the server offers it, its certificate as it comes, the default: a
MariaDB before 11.4 offers none as installed), `on`
(TLS, its certificate as it comes) or `verify` (signed by an authority the server trusts, valid now, for the name
connected to). For a database server that asks for a client certificate, its certificate and key go under the
database's **More** (pasted as PEM: the key is never shown again and its file is its owner's alone), or
`OPENDMT3_DB_TLS_CERT` and `OPENDMT3_DB_TLS_KEY` (each with a `_FILE` twin). A failure is said in the row that
failed: an authority the server does not trust, an expired certificate, one for another name, a client certificate
asked for or refused, a key that is not its certificate's.

`GET`, `POST /api/v1/server/trust` and `DELETE /api/v1/server/trust/{fingerprint}` do the same ([api.md](api.md)),
and on the command line `trust`, `trust-add FILE` and `trust-remove FINGERPRINT`.

## Over the internet

[Playing from outside your home](internet.md) has the name, the router's forwards and HTTPS: `./dmt3 expose NAME`
puts Caddy in front of the site with a certificate it gets and renews by itself (the admin pages too, at
`https://NAME:4731/`, only with `--admin-public`), and the server's own command line writes the same settings for a
Caddy beside it (`opendmt3-server expose NAME`, with `--admin-public` too). By hand, with Caddy or another reverse
proxy on the server PC: the site behind it on the server PC only (`--web-host 127.0.0.1`), the proxy's forwarded
headers believed from its address alone (`--proxy 127.0.0.1`), the game's port opened as it is.

Cabinets behind one router share its address: the game's port takes up to 16 of them from one address, and 64 in all.

## Many players at once

One server answers its cabinets, its site's visitors and the programs using its API at the same time, and none of
them can take it from the others. These are the limits, per sender (an address; an IPv6 /64 counts as one) or per
caller (a sign-in on the site, or an API token):

| What | Limit | Past it |
| :--- | :--- | :--- |
| Cabinets | 64 links in all, 16 from one address | The link is closed at once |
| A cabinet's link | 10 seconds to answer the handshake; 90 seconds without a message ends it; 15 seconds to read what is sent; 16 logins or results waiting for the database | The link is closed (what it left unread thrown away); past 16, its next messages wait their turn |
| What one address sends the game's port | 64 KB a minute over all its links (a cabinet sends a few hundred bytes a minute) | Its links are closed until the minute ends |
| Results | 8 stages a card login, only modes, patterns and songs the game has | Not kept, one log line a link |
| Sign-ins | 20 a minute from one address; in 10 minutes, 5 wrong passwords for one ID from one address (its other IDs go on), 30 from one address for any IDs, 10 for one ID from anywhere (never for the server PC itself); each site's door counts its own, and the admin door holds back none of the visits only this PC makes; a banned account's right password is no wrong one; 2 password checks at once | 429 with Retry-After |
| Requests at once | 1 per caller, 8 per address; up to 32 more of each wait their turn | 429 with Retry-After |
| The server's work | 30 seconds of processor time a minute per caller, 90 per address (a page takes a few milliseconds; a file of every play on a long history a few seconds) | 429 with Retry-After until enough of the minute has passed |
| A request's body | 64 KB, but the uploads: an admin's backup up to 256 MB and song list up to 64 MB, a player's picture up to 2 MB; beside an upload form's file, 64 KB of fields and boundaries, 8 KB of headers a part; each counted as it comes, a body sent in chunks too | 413, or the form's page says it |

The site's files (its styles, fonts, pictures and the launcher's updates) are not counted. Retry-After says in seconds
when to ask again; the site shows the same in a page of its own.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/chart-server-dark.svg">
    <img alt="64 cabinets and 20 visitors that never pause, for three minutes, on a history of 300,000 plays, before and after the server's work: a cabinet's keep-alive, median, 7,802 milliseconds before and 6.8 after; a card login, median, 6,363 before and 136 after; a page of the site, median, 7,714 before and 235 after; a page of the site, 95th percentile, 10,816 before and 745 after. Pages answered in the three minutes: 500 before, 12,103 after. The server held 91 MB of memory" src="images/chart-server-light.svg" width="100%">
  </picture>
</p>

The cabinets' links never wait for the site's work:

- **Threads.** Every query, page and answer of the site runs on two worker threads, every write of the game server on
  a thread of its own, and its logins' reads on two more beside it.
- **Kept lists.** The lists made from everyone's plays (rankings, songs, a song's boards, a DJ's page) are made once
  and kept until the plays change. On a PostgreSQL, MySQL or MariaDB server a list of everyone's plays is kept for
  2 seconds whatever the plays do, then made again behind the answers that keep showing it: there a new play shows on
  those pages within about 2 seconds (a DJ's own page at once, as on SQLite).
- **A database held by another program.** A write waits up to 15 seconds for it, and the game server's own writes (a
  player's results, a session) are tried again until they go through: a player is never told the database is busy,
  and their link stays while it waits.
- **A restore or a reset of plays** from the admin pages or the API holds the game server's writes and reads
  while it works, so no play is lost between the backup it makes first and the copy (or the deletion). The command
  line's `--restore` cannot hold them, so stop the server first for that one.
- **Pictures.** Reading a song list from the client data converts its pictures on up to 8 of the server's cores at
  once, fewer when the server may use fewer (a container started with `--cpus 2` uses two).

## Without internet

The server needs no internet once it is installed. [A closed network](closed-network.md) has what to bring in from a
PC that has internet (the Windows package, the image as a file, or the libraries), and HTTPS with Caddy's own
authority or yours.

## Removing a server

- **Docker**: `./dmt3 remove` takes the containers (Caddy's too) and the image the server runs away and keeps the
  data volume; `./dmt3 remove --delete-data` deletes the data too, Caddy's volumes with it (its certificates and its
  local authority, even after `expose --off`), after a backup read out into this folder
  (`opendmt3-backup-<time>.sqlite`, readable by its owner alone: it holds the card numbers), and asks first (`--yes`
  does not). It then looks at what Docker still has of the project, and names any volume left instead of saying all
  went. The copy of the repository or the package is then deleted like any folder.
- **On Windows, Linux or macOS, and with Python**: `opendmt3-server remove` stops the server; `--delete-data` deletes
  the data folder too, after a backup kept beside it (its owner's alone). On Windows it then takes out the firewall
  rules `firewall` made, asking Windows for an administrator only when such a rule is there; the data never waits on
  that question, and when it is answered no the rules stay, said as such (`opendmt3-server firewall --remove` takes
  them out later). A package put nothing anywhere but its own folder: deleting that folder removes it. The one-line
  installs' own removal (`--uninstall`, or `OPENDMT3_SERVER_UNINSTALL` on Windows) removes the program and keeps the
  data.
- **On Kubernetes**: `helm uninstall`, then the data volume with `kubectl delete pvc` ([On Kubernetes](kubernetes.md));
  the admin pages' **Server** names both with the release's own names.
- **In the launcher**: the launcher's own removal ([Playing on your PC](install.md)).

`./dmt3 repair` and `opendmt3-server repair` come first when something is broken: the image again and the
container afresh, or the package's files checked against its list (each damaged one named, the fix being the zip or
the `.tar.gz` unpacked again over the folder), the data folder and the ports.

## What to keep private

- A player's card number logs that player in at the cabinet by itself, as a real card would. The site shows it only
  to its owner (My account, behind Show); the launcher puts it in `openDMT3-card.txt` in openDMT3's own folder while
  the game runs, readable by that PC's user. A new password also makes a new card number, and so does **Move to a new
  card** on My account (or an admin's **New card**): the old number stops logging in at once, and the server keeps it
  only as a hash, so it is never dealt again and a cabinet's tries of it are counted for the admin.
- The database (`data/openDMT3.sqlite`) and its backups (`data/backups/`) hold the card numbers too, and the
  passwords only as slow hashes.
- `data/web.secret` signs the sign-ins: whoever has it can make one. A new one signs everybody out.

openDMT3 makes these files readable by their owner only (on Linux and macOS).

## Command line

`python -m opendmt3.server` (or the container's command):

| Option | Does |
| :--- | :--- |
| `--data DIR` | The folder for the database and files (`OPENDMT3_DATA`; `data` by default) |
| `--host ADDRESS` | The address to listen on: `0.0.0.0` for other PCs (`127.0.0.1` by default) |
| `--web-host ADDRESS` | The site's address to listen on, when not `--host`'s: `127.0.0.1` behind a proxy on the server PC |
| `--port N`, `--web-port N` | The game's port (4725, `OPENDMT3_GAME_PORT`) and the site's (4730, `OPENDMT3_WEB_PORT`; 0 for no site) |
| `--admin-port N`, `--admin-host ADDRESS` | The admin pages' port (4731, `OPENDMT3_ADMIN_PORT`; 0 for none) and the address they listen on (`127.0.0.1`, this PC alone, `OPENDMT3_ADMIN_HOST`; `0.0.0.0` for the network too) |
| `--database URL` | The database to serve from: a server's address, `postgresql://`, `mysql://` or `mariadb://USER@HOST[:PORT]/NAME`, its password apart in `OPENDMT3_DB_PASSWORD` (`OPENDMT3_DATABASE`; without one, the data folder's SQLite file or what the Server tab kept). A start that changes the database copies the SQLite file there first ([Settings](#settings)) |
| `--ops-port N`, `--ops-host ADDRESS` | The operations port, for health checks and the metrics (4729, `OPENDMT3_OPS_PORT`; 0 for none), and its address (`127.0.0.1`, this PC alone, `OPENDMT3_OPS_HOST`) ([Health and metrics](#health-and-metrics)) |
| `--role all\|game\|site\|admin` | The services this process runs: all of them (the default), or one of them apart on a database server (`OPENDMT3_ROLE`) ([The services apart](#the-services-apart)) |
| `--metrics` | The metrics at `/metrics` on the operations port (`OPENDMT3_METRICS=1`; a token asked for with `OPENDMT3_METRICS_TOKEN`) |
| `--admin-on-site-port` | The admin pages on the site's port too, at `/admin/` (one port for both, as behind one Ingress; `OPENDMT3_ADMIN_ON_SITE_PORT`) |
| `--admin-host-bind ADDRESS`, `--admin-host-port N` | In a container, the server PC's side of the admin port, which compose passes (`OPENDMT3_ADMIN_HOST_BIND` from `ADMIN_BIND`, `OPENDMT3_ADMIN_HOST_PORT` from `ADMIN_PORT`): a loopback address keeps the admin pages to this PC (and their door never holds back its visits), any other opens them to the network; the links and redirects to them name that port. Outside a container the listener's own address and port say it |
| `--admin-address URL` | The admin pages' public address behind the proxy, which `./dmt3 expose --admin-public` passes (`OPENDMT3_ADMIN_ADDRESS`, `https://NAME:PORT/`): the links and redirects to them name it as it is |
| `--catalog PATH` | Imports the song list (with its jackets and the DJ cards) from the client data in a folder or in an archive (`OPENDMT3_ARCHIVE_PASSWORD` for its password), or from a song list, each part one line, then starts. Run as root on a data folder someone else owns, root only reads: the data folder is written as its owner |
| `--catalog PATH --save FILE` | Saves the song list from `PATH` into `FILE` (a folder: `opendmt3-song-list.zip` in it) instead, checked as a server takes it, and exits; the server's data is not touched |
| `--game FOLDER` | The folder holding the client data, which the admin pages' **Song list** finds and imports again (`OPENDMT3_GAME`; in Docker, `GAME_DIR`) |
| `--site-address URL` | The site's address as the players reach it, for the message to send a player, the invite and the admin pages' links to the players' site (`OPENDMT3_SITE_ADDRESS`; in Docker, `SITE_ADDRESS`); without it, the host the admin's browser used, on the site's port |
| `--add-player ID [--password P] [--dj NAME] [--admin] [--if-no-accounts]` | Makes an account in the database the server serves from, prints it (a password given is never printed back), and exits; `--if-no-accounts` makes it only while that database has no account (the Helm chart's first account). A database server that does not answer yet is waited for as a start waits |
| `--backup`, `--backups`, `--restore NAME` | Backs up now, lists the backups, puts the database back to one |
| `--copy-database URL [--replace]` | The **Server** tab's Try the copy: the database backed up, its rows put into the database at `URL` (`postgresql://USER@HOST/NAME`, `mysql://...`, `mariadb://...`; its password from `OPENDMT3_DB_PASSWORD`) and counted on both sides, then none of them kept; prints each table's rows. `--replace` lets the switch replace what that database holds ([Settings](#settings)) |
| `--database-state` | The database the last run served from, the one the next start opens, whether that start switches (copying the data first) and why the last one did not |
| `--trust`, `--trust-add FILE`, `--trust-remove FINGERPRINT` | The trusted authorities with their facts; trusts the certificate authorities in a PEM file (`-`: from standard input), each checked first; stops trusting one added here ([Trusted authorities](#trusted-authorities)) |
| `--proxy ADDRESS` | The reverse proxy in front of the site and the admin pages, by the address its connections come from (several with commas): its forwarded headers are believed from there alone |
| `--webhook URL` | The chat webhook for new first places |
| `--setup-only` | Does `--catalog` and `--add-player`, then exits without serving |
| `--count-accounts` | Prints how many accounts the database the server serves from has (0 before its first start), and exits |
| `--switch-only` | Makes the switch the next start would make (the data folder's SQLite file copied into the database server the settings name, waited for while it starts), says it, and exits; a refusal in one line leaves the data where it was. A server that still serves from that file is stopped first |
| `sign-in COMMAND ...` | The sign-in providers and the players' ways in, as the **Sign-in** tab has them: `providers`, `show`, `add`, `set`, `order`, `remove`, `test`, `test-person`, `find`, `check`, `export`, `invite`, `invitations`, `revoke`, `identities`, `link`, `unlink`, `let-in`, `home`, `admin-from` (`sign-in --help`) |
| `--verbose` | Logs every message of the game with its first bytes |

When something does not work, see [Troubleshooting](troubleshooting.md).
