"""./dmt3 setup's wizard: a server set up in paged steps in the terminal, one question a page.

Welcome, Docker and ports, the address players type, the admin's ID, its password, the song list (from your game
folder, an archive holding it, or a song list the launcher saved), the installer to hand out, a page that confirms
them all, the setup's progress line by line, and what to do next. Each page shows at
once what its answer means (its preview); Esc goes back a page and Enter on to the next one.

The pages are plain functions of the answers (Answers) and of what they look at on this PC (an environment the front
door gives: FrontDoor in ./dmt3; the tests give a made-up one), so they are tested without a terminal. They are drawn
with curses, or asked as plain numbered prompts when the terminal cannot draw (TERM=dumb, no curses, a window too
small). Plain Python 3, as the front door is.

DMT3_WIZARD_CAPTURE=FOLDER writes each page's screen, as drawn, to FOLDER/NN-name.txt (the guide's and the tests'
text captures).
"""

import getpass
import importlib.util
import os
import sys
import threading
import time
import urllib.parse

def _words():
    """The setup's words in the system's language (wizard_words.py, beside this file), loaded by its path as ./dmt3
    loads this one."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wizard_words.py")
    spec = importlib.util.spec_from_file_location("dmt3_wizard_words", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Each English text of the pages in the language the system is shown in (Korean, else English), and a paragraph the
# English breaks into lines by hand as one in Korean.
words = _words()
tr, para = words.tr, words.para

# The site's and the game's ports, as the server publishes them (compose.yaml), unless this server has others
# (Answers.ports, from the front door).
WEB_PORT, GAME_PORT = 4730, 4725
# The admin pages' own port (a site of their own, docs/admin.md), on this PC unless the Access page opens it.
ADMIN_PORT = 4731
# The rules of an ID and a password, as the server's accounts take them (opendmt3/server/services/accounts.py).
ID_MAX, PASSWORD_MIN, PASSWORD_MAX = 8, 6, 16
# The smallest window the pages are drawn in; a smaller one is asked to grow, or the plain prompts are used.
MIN_COLUMNS, MIN_LINES = 64, 20
# How long the typing stops before a typed path is looked at (each look reads the game's archives' indexes).
IDLE = 0.35
# The installer's choices.
BUILD, FILE, NONE = "build", "file", "none"


# ------------------------------------------------------------------------------------------------ the answers

class Answers:
    """What the person chose, and what the pages looked at on the way (each None until looked at)."""

    def __init__(self):
        # Docker's checks as (key, ok, text, fix), and the LAN addresses as (address, where it is).
        self.docker = None
        self.addresses = None
        self.address = None
        # This server's ports: the game's, the site's and the admin pages' (answers_for gives the ones it has).
        self.ports = (GAME_PORT, WEB_PORT, ADMIN_PORT)
        # Who may open the admin pages: "no", this PC alone (the usual), or "yes", other PCs on its network too.
        self.admin_network = "no"
        # How many accounts the server's database has: None when it cannot be told yet, False before looking.
        self.accounts = False
        self.admin = "BOSS"
        # The password typed twice, or nothing: one is made and shown once at the end.
        self.password = ""
        self.again = ""
        self.game = ""
        # An archive's password, when the game's archive has one (asked on the game page only then).
        self.archive_password = ""
        # The game's files found in the usual places (each with its line), and each looked-at path's look and mounts.
        self.found = None
        self.surveys = {}
        self.mounts = {}
        self.installer = None
        self.installer_file = ""
        # The setup's lines as it runs: {key: [state, text]}, and what it gave back.
        self.progress = {}
        self.made_password = None
        self.failed = None
        self.done = False

    def game_path(self):
        """The game folder typed, as a path of this PC ("" for none)."""
        return clean_path(self.game) if self.game.strip() else ""

    def installer_path(self):
        """The installer file typed, as a path of this PC ("" for none)."""
        return clean_path(self.installer_file) if self.installer_file.strip() else ""

    def survey(self):
        """The look at the path typed (with the password typed), or None when it was not looked at yet."""
        return self.surveys.get((clean_path(self.game), self.archive_password)) if self.game.strip() else None

    def kept(self):
        """(mounts, refused, readable by the server) of the game folder typed, or None before it was looked at (or
        when what was typed is no folder: an archive or a song list is read once, never kept mounted)."""
        return self.mounts.get(clean_path(self.game)) if self.game.strip() else None

    def needs_password(self):
        """True when the look at the path typed says its archive has a password (or the one typed is not its)."""
        found = self.survey()
        return bool(found) and found.get("key") in ("error.source.password", "error.source.wrong_password")


def answers_for(env):
    """The answers a run starts from: what the server has now (env.current: the players' address kept, whether the
    admin pages are open to the network, its ports), so a setup run again changes nothing its pages do not change; a
    server set up the first time has none of it, and starts from the usual."""
    a = Answers()
    now = env.current() if hasattr(env, "current") else {}
    a.ports = tuple(now.get("ports") or a.ports)
    kept = now.get("address")
    if kept:
        # The site's own port at a host is that host, as the Address page lists this PC's; any other address (a name
        # on another port, HTTPS through Caddy) stays whole, offered first and kept as it is.
        parts = urllib.parse.urlsplit(kept)
        bare = parts.scheme == "http" and parts.port == a.ports[1] and parts.path in ("", "/") and parts.hostname
        a.address = parts.hostname if bare else kept
    a.admin_network = "yes" if now.get("admin_network") else "no"
    return a


# ------------------------------------------------------------------------------------------------ paths

def clean_path(text):
    """A typed or pasted path as a path of this PC: quotes around it off, ~ for the home folder, and a Windows path
    (C:\\Users\\...) as WSL sees it (/mnt/c/Users/...) when that drive is mounted there."""
    text = text.strip()
    # A path pasted from a file manager often comes in quotes.
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1]
    if len(text) >= 3 and text[1] == ":" and text[2] in "\\/" and text[0].isalpha():
        drive = "/mnt/%s" % text[0].lower()
        if os.path.isdir(drive):
            # The Windows drive's folder under WSL, with the slashes turned.
            text = drive + "/" + text[3:].replace("\\", "/")
    return os.path.expanduser(text)


def complete(text):
    """Tab on a typed path: (the path completed as far as every match agrees, the names that match). A single folder
    gets its slash; letter case is ignored when nothing matches as typed (Windows' folders)."""
    path = clean_path(text) if text.strip() else ""
    head, tail = os.path.split(path)
    try:
        names = sorted(os.listdir(head or "."))
    except OSError:
        return text, []
    # Hidden names only when a dot was typed.
    names = [n for n in names if tail.startswith(".") or not n.startswith(".")]
    matches = [n for n in names if n.startswith(tail)]
    if not matches:
        # Windows' folders are named in any case; typing "desk" should find "Desktop".
        matches = [n for n in names if n.lower().startswith(tail.lower())]
        if not matches:
            return text, []
        tail = matches[0][:len(tail)]
    common = os.path.commonprefix(matches) if len(matches) > 1 else matches[0]
    done = os.path.join(head, common) if head else common
    if len(matches) == 1 and os.path.isdir(done):
        done += os.sep
    return done, matches


# ------------------------------------------------------------------------------------------------ lines

def good(text):
    """A line of a check that passed."""
    return (text, "ok")


def bad(text):
    """A line of a check that did not."""
    return (text, "bad")


def plain(text=""):
    """A line of words."""
    return (text, None)


def dim(text):
    """A line that says how, less loud than the rest."""
    return (text, "dim")


def marker(tone):
    """What stands before a line, so it reads the same without colour: ok, no, or nothing."""
    return {"ok": "ok  ", "bad": "no  "}.get(tone, "")


def site(address, a=None):
    """The site's address at an address of this PC, on the site's port this server has (a's), or a whole address as it
    was kept (one through a proxy, or a name)."""
    if "://" in address:
        return address
    return "http://%s:%d/" % (address, (a.ports if a else (GAME_PORT, WEB_PORT, ADMIN_PORT))[1])


def host_of(address):
    """The host of an address as the Address page keeps it: a bare one, or the host of a whole address."""
    return (urllib.parse.urlsplit(address).hostname or address) if "://" in address else address


def lan_host(a):
    """The host other PCs of the network reach this PC at: the address chosen when it is one of this PC's, else the
    first of this PC's addresses that is no loopback one, else this PC's own."""
    if a.address and "://" not in a.address and not a.address.startswith("127."):
        return a.address
    others = [addr for addr, _ in (a.addresses or []) if "://" not in addr and not addr.startswith("127.")]
    return others[0] if others else "127.0.0.1"


def short(text, room=84):
    """A long path shown by its end, where the folders that tell it apart are."""
    return text if len(text) <= room else "..." + text[-(room - 3):]


def size(n):
    """A file's size in words."""
    return "%.1f MB" % (n / 1048576.0) if n >= 1048576 else "%d KB" % max(1, n // 1024)


# ------------------------------------------------------------------------------------------------ fields

class Text:
    """A line to type in: its answer's name in Answers, its label, hidden letters (a password), and Tab completion
    (a path)."""

    def __init__(self, attr, label, secret=False, paths=False):
        self.attr, self.label, self.secret, self.paths = attr, label, secret, paths

    def shown(self, a):
        return True


class Choice:
    """One of a few options: its answer's name, its label, and the options as (value, words) for the answers."""

    def __init__(self, attr, label, options):
        self.attr, self.label, self.options = attr, label, options

    def shown(self, a):
        return True


class PathOnly(Text):
    """A path typed only when its choice asks for one (the installer's file)."""

    def __init__(self, attr, label, when):
        super().__init__(attr, label, paths=True)
        # (the answer's name, its value) that shows this field.
        self.when = when

    def shown(self, a):
        return getattr(a, self.when[0]) == self.when[1]


# ------------------------------------------------------------------------------------------------ pages

class Page:
    """One step of the wizard: its short name for the steps' row, its title, the lines above its question, the
    question (its fields), what the answer means (the preview), a slow look-up to run while the person waits
    (pending), and the check on Next (leave: the words that keep the page, or None)."""

    name = ""
    title = ""
    # The page's own keys, said in the footer.
    keys = ""
    # Whether Esc may leave it (the progress and the last page say no).
    back = True

    def can_back(self, a):
        """Whether Esc may leave the page now."""
        return self.back

    def again(self, a):
        """True when Enter looks at the page's own facts again instead of going on (the Docker page while something
        stops the setup): what it looked at is forgotten here, so the next look is a new one."""
        return False

    def skip(self, a):
        return False

    def body(self, a, env):
        return []

    def fields(self, a, env):
        return []

    def preview(self, a, env):
        return []

    def pending(self, a, env):
        return None

    def leave(self, a, env):
        return None

    def key(self, a, env, k):
        return False


class Welcome(Page):
    name, title = "Welcome", "Set up an openDMT3 server"

    def body(self, a, env):
        return ([plain(text) for text in para("This sets up an openDMT3 server: the game connects to it, and its site "
                                              "keeps",
                                              "the logins, the records and the launcher to download.")] +
                [plain(),
                 plain(tr("It will:")),
                 plain(tr("  1. check Docker and the ports the server uses (%d, %d and %d)") % a.ports)] +
                # Short enough that the page stands whole in a terminal of 80 x 24 in either language (the song
                # list's page says what the server takes from the client data).
                [plain(tr("  2. ask for the server's address, who may open the admin pages, the admin's ID and "
                          "password, the song list and the installer to hand out")),
                 plain(tr("  3. show every answer on one page before anything is done")),
                 plain(tr("  4. get the server's image, make the account, read the song list, start it")),
                 plain(),
                 plain(tr("What you need:")),
                 plain(tr("  - Docker, running on this PC")),
                 plain(tr("  - your own client data (a folder or an archive), or a song list the launcher saved")),
                 plain(),
                 # No key is named here: the drawn pages say theirs at the bottom, the plain prompts in each prompt.
                 dim(tr("Every page can be changed later."))])


class Docker(Page):
    name, title = "Docker", "Docker and ports"
    keys = "r  checks again"

    def pending(self, a, env):
        if a.docker is None:
            return lambda: setattr(a, "docker", env.docker_checks())
        return None

    def body(self, a, env):
        if a.docker is None:
            return [dim(tr("Looking at Docker and the ports..."))]
        out = []
        for key, ok, text, fix in a.docker:
            out.append(good(text) if ok else bad(text))
            if not ok and fix:
                out.append(dim(tr("      fix: ") + fix))
        return out

    def preview(self, a, env):
        if a.docker is None:
            return []
        if blocking(a.docker):
            return [bad(tr("The server cannot start until these are fixed."))]
        return [good(tr("Docker is ready, and the ports are free for the server."))]

    def again(self, a):
        if a.docker is not None and blocking(a.docker):
            # Enter checks again: what was looked at is forgotten, and the page's next look is a new one.
            a.docker = None
            return True
        return False

    def leave(self, a, env):
        if a.docker is None:
            return tr("Docker is still being looked at.")
        if blocking(a.docker):
            # Not reached by Enter (again() looks first); kept for a caller that asks leave() alone.
            return tr("The server cannot start until the problems above are fixed.")
        return None

    def key(self, a, env, k):
        if k in ("r", "R"):
            # Looked at again on the next idle moment.
            a.docker = None
            return True
        return False


def blocking(checks):
    """The checks that stop the setup: every failed one but the image's, which the setup builds itself."""
    return [c for c in checks if not c[1] and c[0] != "image"]


class Address(Page):
    name, title = "Address", "This server's address"
    keys = "Up/Down  choose"

    def pending(self, a, env):
        if a.addresses is None:
            def look():
                a.addresses = env.addresses() or [("127.0.0.1", "this PC only")]
                if a.address and a.address not in [addr for addr, _ in a.addresses]:
                    # The address this server was set up with, though not one of this PC's now (a name, an address
                    # over HTTPS through Caddy): first, and Enter keeps it.
                    a.addresses.insert(0, (a.address, "kept for this server"))
                # The first address found is the one most likely on the LAN.
                a.address = a.address or a.addresses[0][0]
            return look
        return None

    def body(self, a, env):
        if a.addresses is None:
            return [dim(tr("Looking at this PC's addresses..."))]
        return [plain(text) for text in para("Players reach the server at this PC's address: in their browser for the "
                                             "site, and",
                                             "in the launcher. These are the addresses this PC has on its networks.")]

    def fields(self, a, env):
        # Each address with where it is (an interface's name, or the front door's words for it, said in the system's
        # language).
        return [Choice("address", "Address", lambda: [(addr, "%-15s  %s" % (addr, tr(where)))
                                                       for addr, where in (a.addresses or [])])]

    def preview(self, a, env):
        if not a.address:
            return []
        out = [good(tr("The site: ") + site(a.address, a)),
               good(tr("The game: %s:%d") % (host_of(a.address), a.ports[0]))]
        if host_of(a.address).startswith("127."):
            out.append(dim(tr("Only this PC reaches this address; other PCs need one of the others.")))
        return out


def admin_site(address, a=None):
    """The admin pages' address at an address of this PC, on the admin pages' own port this server has (a's)."""
    return "http://%s:%d/" % (host_of(address), (a.ports if a else (GAME_PORT, WEB_PORT, ADMIN_PORT))[2])


class AdminAccess(Page):
    name, title = "Access", "Who may open the admin pages"
    keys = "Up/Down  choose"

    def body(self, a, env):
        lines = para("The admin pages are a site of their own, on port %d. Only this PC opens them, unless",
                     "you let the other PCs on this network open them too (a server with no screen of its",
                     "own is run from another PC that way).")
        # The port in the first line: the English's, or the Korean's one line.
        return [plain(lines[0] % a.ports[2])] + [plain(text) for text in lines[1:]]

    def fields(self, a, env):
        return [Choice("admin_network", "Admin pages",
                       lambda: [("no", tr("This PC only")), ("yes", tr("This PC and the other PCs on its network"))])]

    def preview(self, a, env):
        here = admin_site("127.0.0.1", a)
        if a.admin_network != "yes":
            return [good(tr("The admin pages: %s (this PC only)") % here)]
        return [good(tr("The admin pages: ") + admin_site(lan_host(a), a)), good(tr("On this PC also ") + here)]


class AdminId(Page):
    name, title = "Admin", "The first admin account"

    def pending(self, a, env):
        if a.accounts is False:
            return lambda: setattr(a, "accounts", env.accounts())
        return None

    def body(self, a, env):
        if a.accounts is False:
            return [dim(tr("Looking at the server's database..."))]
        if a.accounts:
            return [plain(tr("Accounts in the server's database already: %d.") % a.accounts),
                    plain(tr("No account is made: sign in with the admin account you have."))]
        return [plain(text) for text in para("The owner's account, with the admin pages: you sign in to the site with "
                                             "it, and play",
                                             "with it too. Its ID is what the game's keypad types.")]

    def fields(self, a, env):
        return [] if a.accounts else [Text("admin", "ID")]

    def preview(self, a, env):
        if a.accounts:
            return [good(tr("The admin account you have stays as it is."))]
        rules = id_rules(a.admin)
        out = [(text, "ok" if ok else "bad") for ok, text in rules]
        if all(ok for ok, _ in rules):
            out.append(dim(tr("Signs in as %s (IDs are kept in capitals).") % a.admin.strip().upper()))
        return out

    def leave(self, a, env):
        if a.accounts is False:
            return tr("The database is still being looked at.")
        if a.accounts:
            return None
        failed = [text for ok, text in id_rules(a.admin) if not ok]
        return failed[0] if failed else None


def id_rules(login_id):
    """Each rule of an ID as (met, words)."""
    login_id = login_id.strip()
    return [(1 <= len(login_id) <= ID_MAX, tr("1 to %d characters") % ID_MAX),
            (bool(login_id) and login_id.isascii() and login_id.isalnum(), tr("only letters and digits"))]


class Password(Page):
    name, title = "Password", "The admin's password"
    keys = "Up/Down  the other box"

    def skip(self, a):
        # No account is made: no password to choose.
        return bool(a.accounts)

    def body(self, a, env):
        lines = para("Type a password twice, or leave both empty and one is made for you; it is shown once",
                     "at the end. The game's keypad types it too: %d to %d letters or digits.")
        # The rule's numbers in the last line: the English's second, or the Korean's one line.
        return [plain(text) for text in lines[:-1]] + [plain(lines[-1] % (PASSWORD_MIN, PASSWORD_MAX))]

    def fields(self, a, env):
        return [Text("password", "Password", secret=True), Text("again", "Again", secret=True)]

    def preview(self, a, env):
        if not a.password and not a.again:
            return [good(tr("A password is made for you and shown once at the end."))]
        return [(text, "ok" if ok else "bad") for ok, text in password_rules(a.password, a.again)]

    def leave(self, a, env):
        if not a.password and not a.again:
            return None
        failed = [text for ok, text in password_rules(a.password, a.again) if not ok]
        return failed[0] if failed else None


def password_rules(password, again):
    """Each rule of a password typed twice as (met, words)."""
    return [(PASSWORD_MIN <= len(password) <= PASSWORD_MAX, tr("%d to %d characters") % (PASSWORD_MIN, PASSWORD_MAX)),
            (bool(password) and password.isascii() and password.isalnum(), tr("only letters and digits")),
            (bool(password) and password == again, tr("typed the same twice"))]


class Game(Page):
    name, title = "Game", "The song list"
    keys = "Tab  completes   Up/Down  one found"

    def pending(self, a, env):
        if a.found is None:
            return lambda: setattr(a, "found", env.found_games())
        path = clean_path(a.game) if a.game.strip() else None
        if path and (path, a.archive_password) not in a.surveys:
            def look():
                found = env.survey(path, a.archive_password or None)
                a.surveys[(path, a.archive_password)] = found
                # The mounts only for a game folder found: they walk the folder (an archive or a song list is read
                # once, never kept mounted).
                if found.get("kind") == "folder" and found.get("ready"):
                    a.mounts[path] = env.mounts(path)
            return look
        return None

    def body(self, a, env):
        out = [plain(text) for text in para(
            "Type or paste the path to your client data: its folder (or a folder above it), an",
            "archive holding it (.zip, .7z, .rar; a split one by its first part), or a song list",
            "the launcher saved. The server reads only the song list, which holds the jackets and",
            "the DJ cards too. Empty: none now; ./dmt3 catalog PATH imports it later.")]
        if a.found is None:
            out.append(dim(tr("Looking in the usual places...")))
        elif a.found:
            out.append(plain(tr("Found on this PC:")))
            chosen = clean_path(a.game) if a.game.strip() else None
            for item in a.found[:5]:
                # Each with its one line, as the admin pages' Song list shows it.
                out.append(plain(("> " if item["path"] == chosen else "  ") + short(item["path"])))
                out.append((("      " + item["line"]), "ok" if item["ready"] else "bad"))
        return out

    def fields(self, a, env):
        fields = [Text("game", "Path", paths=True)]
        if a.needs_password() or a.archive_password:
            # Only for an archive that has one.
            fields.append(Text("archive_password", "Password", secret=True))
        return fields

    def preview(self, a, env):
        if not a.game.strip():
            return [dim(tr("No song list now: songs show as numbers until ./dmt3 catalog PATH imports it."))]
        found = a.survey()
        if found is None:
            return [dim(tr("Looking at it..."))]
        out = [(found["line"], "ok" if found["ready"] else "bad")]
        if not found["ready"]:
            return out
        if found["kind"] == "folder":
            out.append(good(tr("the client data: ") + short(found["path"], 78)))
        elif found["kind"] == "archive":
            out.append(dim(tr("only the files the server needs are taken out, into a folder of its own, then removed")))
        # Each part's line as the server says it, in the system's language.
        out += [(words.part(text), "ok" if ok else "bad") for ok, text in found["parts"]]
        kept = a.kept()
        if kept:
            mounts, refused, readable = kept
            if len(mounts) > 1:
                out.append(good(tr("links inside it are followed (more folders mounted read-only: %d)") %
                                (len(mounts) - 1)))
            for path in refused:
                out.append(bad(tr("links into %s cannot be followed in the container") % path))
            out.append(good(tr("the admin pages' Song list, Import: offered")) if readable else
                       dim(tr("the admin pages' Song list, Import: not offered (only its owner reads these files); "
                              "./dmt3 catalog imports it again")))
        return out

    def leave(self, a, env):
        if not a.game.strip():
            return None
        found = a.survey()
        if found is None:
            # Pressed before the look finished: the page says when it has.
            return tr("It is still being looked at.")
        if not found["ready"]:
            return found["line"]
        return None

    def key(self, a, env, k):
        if k in ("up", "down") and a.found:
            # One found, the next or the one before, put in the box.
            paths = [item["path"] for item in a.found[:5]]
            chosen = clean_path(a.game) if a.game.strip() else None
            at = paths.index(chosen) if chosen in paths else -1
            at = (at + (1 if k == "down" else -1)) % len(paths)
            a.game = paths[at]
            return True
        return False


class Installer(Page):
    name, title = "Installer", "The installer to hand out"
    keys = "Up/Down  choose   Tab  to the path"

    def options(self, a, env):
        """The choices: the one ./dmt3 build left (when there is one), a file, none for now."""
        built = env.default_installer()
        out = [(BUILD, tr("The one ./dmt3 build left: ") + built)] if built else []
        return out + [(FILE, tr("A file")), (NONE, tr("None for now"))]

    def body(self, a, env):
        if a.installer is None:
            # First shown: the build's own when there is one, else none.
            a.installer = BUILD if env.default_installer() else NONE
        return [plain(tr("The site's Download page hands out the launcher's installer.")),
                plain(tr("./dmt3 build makes one; a file you have works too."))]

    def fields(self, a, env):
        return [Choice("installer", "Installer", lambda: self.options(a, env)),
                PathOnly("installer_file", "File", ("installer", FILE))]

    def chosen(self, a, env):
        """The installer's path as chosen, or None."""
        if a.installer == BUILD:
            return env.default_installer()
        if a.installer == FILE and a.installer_file.strip():
            return clean_path(a.installer_file)
        return None

    def preview(self, a, env):
        if a.installer == NONE:
            return [dim(tr("The Download page says there is no installer yet; ./dmt3 setup --installer FILE puts "
                           "one."))]
        path = self.chosen(a, env)
        if not path:
            return [dim(tr("Type the installer's path."))]
        info = env.installer_info(path)
        if info is None:
            return [bad(tr("no such file: ") + path)]
        return [good(tr("version %s, %s") % (info["version"] or tr("not written in the file"), size(info["size"])))]

    def leave(self, a, env):
        if a.installer == NONE:
            return None
        path = self.chosen(a, env)
        if not path or env.installer_info(path) is None:
            return tr("Choose an installer that is there, or None for now.")
        return None


class Confirm(Page):
    name, title = "Confirm", "Ready to set up"
    keys = "1-6  change that answer"

    def body(self, a, env):
        found = a.survey()
        kept = a.kept()
        if a.accounts:
            admin = tr("accounts in the database: %d (none is made)") % a.accounts
        else:
            admin = tr("%s, password %s") % (a.admin.strip().upper(), tr("typed") if a.password else tr("made for you"))
        if not a.game.strip():
            game, parts = tr("none now (./dmt3 catalog imports it later)"), []
        else:
            game = short(found["path"] if found and found.get("path") else a.game, 70)
            # Its line, then its parts under it, one a line.
            parts = [words.part(text) for _, text in env.lines(found)] if found else []
        installer = Installer().chosen(a, env) if a.installer != NONE else None
        rows = [("1", "Docker and ports", tr("ready")),
                ("2", "Address", site(a.address or "127.0.0.1", a)),
                ("3", "Admin pages", tr("this PC and the other PCs on its network") if a.admin_network == "yes"
                 else tr("this PC only")),
                ("4", "Admin", admin),
                ("5", "Song list from", game),
                ("6", "Installer", installer or tr("none for now"))]
        out = [plain(tr("Nothing is done until Enter. Press a number to change that answer."))]
        # Each answer's name in a column as wide as the widest name in the page's language (Hangul counted as the two
        # columns it takes; 17 at least, as the English has it), its value after it: a Korean name of 19 columns
        # pushed its value out of the column.
        names = [tr(what) for _, what, _ in rows] + ([tr("Import again")] if kept else [])
        column = max([17] + [words.columns(name) for name in names])
        for number, what, value in rows:
            out.append(plain("%s  %s %s" % (number, words.pad(tr(what), column), value)))
            if number == "5":
                out += [plain("   %s %s" % (words.pad("", column), part)) for part in parts]
        if kept:
            out.append(plain("   %s %s" % (words.pad(tr("Import again"), column),
                                           tr("offered on the admin pages' Song list") if kept[2]
                                           else tr("with ./dmt3 catalog"))))
        return out

    def preview(self, a, env):
        return [dim(text) for text in para("Enter starts the setup. It gets the server's image first (pulled, or built "
                                           "when it cannot be),",
                                           "which takes a few minutes the first time.")]


class Progress(Page):
    name, title = "Setup", "Setting up"
    back = False

    def can_back(self, a):
        # Back to change the answers only once the setup stopped at a step.
        return bool(a.failed)

    def pending(self, a, env):
        if not a.progress or a.failed == "again":
            return lambda: run_setup(a, env, self.redraw)
        return None

    def body(self, a, env):
        out = []
        for key, label in STEPS:
            state, text = a.progress.get(key, ("wait", ""))
            tone = {"ok": "ok", "bad": "bad"}.get(state)
            said = {"wait": "waiting", "run": "running", "skip": "skipped", "ok": "", "bad": ""}[state]
            # The step's name in a column of 19 (Hangul counted as two), then its line or its state.
            line = "%s %s" % (words.pad(tr(label), 19), text or (tr(said) if said else ""))
            out.append((("..  " if state == "run" else "    " if state in ("wait", "skip") else "") + line, tone))
        return out

    def preview(self, a, env):
        if a.failed:
            # What to press is said where the keys are (the drawn page's bottom line, the plain prompt).
            return [bad(tr("The setup stopped at %s.") % tr(a.failed))]
        if a.done:
            return [good(tr("The server is set up and running."))]
        return [dim(tr("Each step in turn; the image takes a few minutes the first time."))]

    def leave(self, a, env):
        if a.failed:
            # Enter tries again: every step is safe to run again.
            a.progress, a.failed = {}, None
            return tr("Trying again.")
        return None if a.done else tr("The setup is still running.")

    @staticmethod
    def redraw():
        # Replaced by the screen's own while it is drawn.
        pass


class Done(Page):
    name, title = "Done", "Your server is running"
    back = False

    def body(self, a, env):
        address = a.address or "127.0.0.1"
        # An address of this PC alone is one no other PC reaches: said so, with how to choose another.
        alone = host_of(address).startswith("127.")
        # Each address after its name in a column of 19 (Hangul counted as the two columns it takes).
        out = [plain(tr("The site:")),
               good(words.pad(tr("  on this PC:"), 19) + site("127.0.0.1", a)),
               # (Four spaces in the place of the line above's "ok  ", so the two addresses stand in one column.)
               dim("    " + words.pad(tr("  from other PCs:"), 19) +
                   tr("not reachable at this address (./dmt3 setup again to choose another)")) if alone
               else good(words.pad(tr("  from other PCs:"), 19) + site(address, a)),
               plain()]
        # The admin pages, a site of their own: on this PC, and the network's address too when it was opened to it.
        here = admin_site("127.0.0.1", a)
        opened = a.admin_network == "yes" and not alone
        admin_where = (admin_site(lan_host(a), a) + tr(" (on this PC also %s)") % here) if opened else \
            here + tr(" (this PC only)")
        out += [good(tr("The admin pages:  ") + admin_where), plain()]
        if a.accounts:
            out.append(plain(tr("Sign in with the admin account you have.")))
        elif a.password:
            # A password the owner typed is their own: never shown back on the screen.
            out.append(plain(tr("The admin account:")))
            out.append(plain("  ID        " + a.admin.strip().upper()))
            out.append(plain(tr("  password  ") + tr("the one you typed")))
        else:
            out.append(plain(tr("The admin account (the password is shown only this once):")))
            out.append(plain("  ID        " + a.admin.strip().upper()))
            out.append(plain(tr("  password  ") + (a.made_password or tr("(see the setup's log)"))))
        # The admin pages first: the players' accounts are made there, and each account's message carries the site's
        # address chosen above (the one players reach).
        first = (tr("  1. Open the admin pages, %s, and sign in.") % admin_site(lan_host(a), a) if opened else
                 tr("  1. Open the admin pages, %s on this PC, and sign in.") % here)
        out += [plain(), plain(tr("Next:")), plain(first)]
        if not alone:
            # The accounts first: the Download page asks for a sign-in, and each account's message has it.
            out += [plain(tr("  2. Make the players' accounts on Players: each gives a message to send.")),
                    plain(tr("  3. Send each player their message: it has the site's Download page and the steps."))]
        return out

    def preview(self, a, env):
        # What Enter does here is said where the keys are (the drawn page's bottom line, the plain prompt).
        return [dim(tr("./dmt3 alone lists the other commands."))]


# The setup's lines, in order: the front door's steps by key, the catalog's three parts, and the check.
STEPS = [("image", "Server image"), ("data", "Data folder"), ("account", "Admin account"),
         ("songs", "Song list"), ("jackets", "Jackets"), ("cards", "DJ cards"),
         ("installer", "Installer"), ("server", "Server up"), ("check", "Check")]


def pages():
    """The wizard's pages, in order."""
    return [Welcome(), Docker(), Address(), AdminAccess(), AdminId(), Password(), Game(), Installer(), Confirm(),
            Progress(), Done()]


# The pages the confirm page's numbers go back to, by their class.
CHANGE = {"1": Docker, "2": Address, "3": AdminAccess, "4": AdminId, "5": Game, "6": Installer}


def step(at, ordered, a, forward=True):
    """The page after (or before) the one at `at`, past the pages that skip themselves."""
    move = 1 if forward else -1
    at += move
    while 0 <= at < len(ordered) and ordered[at].skip(a):
        at += move
    return max(0, min(at, len(ordered) - 1))


# ------------------------------------------------------------------------------------------------ the setup

def run_setup(a, env, redraw):
    """Run the setup the answers ask for, each step's line in a.progress as it goes (redraw shows it). Stops at the
    first step that fails (a.failed names it); a.done once the check passed."""
    a.progress, a.failed, a.done = {}, None, False

    def mark(key, state, text=""):
        a.progress[key] = (state, text)
        redraw()

    def stream(key, cmd):
        """A command, its last line of output shown on its step's line while it runs; (code, every line)."""
        mark(key, "run")
        return env.stream(cmd, lambda line: mark(key, "run", line.strip()[:70]))

    # The image first: counting the accounts runs in it.
    code, lines = stream("image", env.build_command())
    if code:
        return fail(a, "image", "Server image", lines, mark)
    # What the image step did, by its own lines (./dmt3 image): found here, pulled, or built from this clone.
    said = " ".join(lines)
    mark("image", "ok", tr("built") if "building the server image" in said else tr("pulled")
         if "pulling the server image" in said else tr("ready"))
    a.accounts = env.accounts()
    if a.address and hasattr(env, "keep_address"):
        # Kept before the server starts, so the server is given it: the message to send a player carries the address
        # chosen here, never the one the admin's own browser used (127.0.0.1 on the server PC).
        env.keep_address(a.address)
    if hasattr(env, "keep_admin_network"):
        # Who may open the admin pages, kept before the server starts: compose.yaml publishes their port by it.
        env.keep_admin_network(a.admin_network == "yes")
    for key, what, cmd in env.plan(a):
        if key == "image":
            continue
        if key == "server" and a.game.strip() and a.kept() and a.kept()[2]:
            # Kept mounted before the server starts, so the admin pages' Song list can import it again.
            env.keep_game(clean_path(a.game))
        code, lines = stream("songs" if key == "catalog" else key, cmd)
        if key == "catalog":
            if code:
                return fail(a, "songs", "Song list", lines, mark)
            # The server's own lines: one for each part, ok or not yet; a part it did not name, said so.
            said = dict(catalog_lines(lines))
            for part in ("songs", "jackets", "cards"):
                text = said.get(part)
                # Judged by the server's own English line, shown in the system's language.
                mark(part, "bad" if text is None or "not yet" in text else "ok",
                     words.part(text) if text else tr("not said by the server"))
            continue
        if code:
            return fail(a, key, dict(STEPS)[key], lines, mark)
        if key == "account":
            # The password the server made, from its line "made ID, DJ name ..., password XXXX".
            made = [line for line in lines if line.startswith("made ")]
            if made and "password " in made[-1]:
                a.made_password = made[-1].rsplit("password ", 1)[1].strip()
            mark(key, "ok", tr("%s, with the admin pages") % a.admin.strip().upper())
        else:
            done = {"data": "made", "installer": "on the Download page", "server": "started"}.get(key)
            mark(key, "ok", tr(done) if done else "")
    for key in ("account", "songs", "jackets", "cards", "installer"):
        if key not in a.progress:
            why = {"account": "the database has accounts", "installer": "none for now"}.get(key, "no song list now")
            mark(key, "skip", tr(why))
    mark("check", "run", tr("waiting for the server"))
    checks = env.check()
    failed = [text for ok, text in checks if not ok]
    if failed:
        return fail(a, "check", "Check", failed, mark)
    mark("check", "ok", tr("the site and the game port answer"))
    a.done = True
    return True


def catalog_lines(lines):
    """The parts the server's --catalog printed: (part, its line) for the song list, the jackets, the DJ cards."""
    out = []
    for line in lines:
        for prefix, part in (("song list:", "songs"), ("jackets:", "jackets"), ("DJ cards:", "cards")):
            if line.startswith(prefix):
                out.append((part, line.strip()))
    return out


def fail(a, key, label, lines, mark):
    """A step that failed: its line says so with the last thing it printed."""
    last = [line.strip() for line in lines if line.strip()]
    mark(key, "bad", (last[-1] if last else tr("failed"))[:70])
    a.failed = label
    return False


# ------------------------------------------------------------------------------------------------ plain prompts

def run_plain(env, ask=input, secret=getpass.getpass, out=print, a=None):
    """The wizard as numbered prompts, one page after another, for a terminal that cannot draw. "b" goes back, Enter
    keeps what is shown; the end of input stops. Returns the exit code."""
    a = a or answers_for(env)
    ordered = pages()
    at = 0
    try:
        while True:
            page = ordered[at]
            if isinstance(page, Progress):
                # Each step's line printed once it is done (ok, a problem, or skipped).
                page.redraw = printer(a, out)
            running = isinstance(page, Progress)
            if running:
                # The setup's title first, then each step's line as it is done (printer).
                out("")
                out(tr("== Step %d of %d: %s") % (at + 1, len(ordered), tr(page.title)))
            # What the page looks up first (each look may give the next: the found folders, then a survey).
            for _ in range(4):
                look = page.pending(a, env)
                if not look:
                    break
                look()
            # A page that asks nothing (the checks, the confirm page, the end) says what its facts mean with them,
            # before its one prompt; a page with questions says it after the answers it is about.
            asks = bool([f for f in page.fields(a, env) if f.shown(a)])
            if not running:
                out("")
                out(tr("== Step %d of %d: %s") % (at + 1, len(ordered), tr(page.title)))
                for text, tone in page.body(a, env):
                    out(marker(tone) + text)
            if not asks:
                for text, tone in page.preview(a, env):
                    out(marker(tone) + text)
            answer = ask_fields(page, a, env, ask, secret, out)
            if answer == "back":
                at = step(at, ordered, a, forward=False) if page.can_back(a) else at
                continue
            if isinstance(page, Confirm) and answer in CHANGE:
                at = next(i for i, p in enumerate(ordered) if isinstance(p, CHANGE[answer]))
                continue
            if page.again(a):
                # Enter on a page that stops the setup: looked at anew (the loop's next turn looks and prints it).
                continue
            if asks:
                for text, tone in page.preview(a, env):
                    out(marker(tone) + text)
            error = page.leave(a, env)
            if error:
                out("!!  " + error)
                continue
            if isinstance(page, Done):
                return 0
            at = step(at, ordered, a)
    except (EOFError, KeyboardInterrupt):
        out("")
        out(tr("Setup stopped."))
        return 1


def printer(a, out):
    """The plain prompts' redraw for the setup's progress: each step's line once it is done."""
    shown = {}

    def redraw():
        for key, label in STEPS:
            state, text = a.progress.get(key, ("wait", ""))
            if state in ("ok", "bad", "skip") and shown.get(key) != (state, text):
                shown[key] = (state, text)
                out("%s%s %s" % (marker({"ok": "ok", "bad": "bad"}.get(state)) or "    ", words.pad(tr(label), 19),
                                  text or state))
    return redraw


def ask_fields(page, a, env, ask, secret, out):
    """Each field of a page asked in turn; "back" when b was typed, a confirm page's number, or None."""
    fields = [f for f in page.fields(a, env) if f.shown(a)]
    if not fields:
        if isinstance(page, Progress) and not a.failed:
            return None
        if isinstance(page, Confirm):
            hint = tr("Enter starts the setup, 1-%d changes an answer, b goes back") % len(CHANGE)
        elif isinstance(page, Progress):
            hint = tr("Enter tries again, b goes back")
        elif isinstance(page, Docker) and a.docker is not None and blocking(a.docker):
            # Enter here looks again (Page.again): going on is not possible until the checks pass.
            hint = tr("Enter checks again, b goes back")
        elif isinstance(page, Done):
            # The last page: there is nothing to go on to.
            hint = tr("Enter closes this")
        else:
            hint = tr("Enter goes on") + (tr(", b goes back") if page.can_back(a) else "")
        reply = ask("[%s] " % hint).strip()
        return "back" if reply.lower() == "b" and page.can_back(a) else reply or None
    for field in fields:
        # A field shown only for one choice is asked after that choice was made.
        if not field.shown(a):
            continue
        if isinstance(field, Choice):
            options = field.options()
            current = getattr(a, field.attr)
            for number, (value, said) in enumerate(options, start=1):
                out("  %d. %s%s" % (number, said, tr("   (chosen)") if value == current else ""))
            reply = ask(tr("%s: number, Enter keeps the chosen one, b goes back: ") % tr(field.label)).strip()
            if reply.lower() == "b":
                return "back"
            if reply.isdigit() and 1 <= int(reply) <= len(options):
                setattr(a, field.attr, options[int(reply) - 1][0])
        else:
            current = getattr(a, field.attr)
            shown = "" if field.secret or not current else " [%s]" % current
            reply = (secret if field.secret else ask)(tr("%s%s (b goes back): ") % (tr(field.label), shown))
            if reply.strip().lower() == "b":
                return "back"
            if reply.strip() or field.secret:
                setattr(a, field.attr, reply.strip())
        # A typed path is looked at before the next question (and the preview).
        look = page.pending(a, env)
        if look:
            look()
    return None


# ------------------------------------------------------------------------------------------------ curses

class Screen:
    """The pages drawn with curses: a title row with the steps, the page's lines, its fields, its preview, and the
    keys at the bottom. Colour only marks ok (green) and a problem (red); the words before each line say the same."""

    def __init__(self, scr, env, a, capture=None):
        import curses
        self.curses, self.scr, self.env, self.a = curses, scr, env, a
        self.ordered = pages()
        self.at, self.focus, self.error, self.capture = 0, 0, "", capture
        self.last_key = time.monotonic()
        # Green for ok, red for a problem, on the terminal's own background; plain where colour is not there.
        self.tones = {"ok": curses.A_BOLD, "bad": curses.A_BOLD, "dim": curses.A_DIM, None: curses.A_NORMAL}
        try:
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_GREEN, -1)
            curses.init_pair(2, curses.COLOR_RED, -1)
            self.tones["ok"] = curses.color_pair(1)
            self.tones["bad"] = curses.color_pair(2) | curses.A_BOLD
        except curses.error:
            pass
        try:
            curses.curs_set(0)
        except curses.error:
            pass

    @property
    def page(self):
        return self.ordered[self.at]

    def put(self, y, x, text, attr=0, foot=False):
        """Text at a place, cut at the window's edge, never past its last cell (curses refuses that one). A page's own
        lines stop above its foot (the line for what was wrong, the rule and the keys: foot=True draws those): a page
        longer than a small window (80 x 24) is cut there, never drawn under the keys, which then read as one with
        what was left of it ("Enter  closene lists the other commands.")."""
        rows, cols = self.scr.getmaxyx()
        if not foot and y >= rows - 3:
            return
        if 0 <= y < rows and x < cols:
            try:
                # Cut by the columns it takes (Hangul two each), never past the window's edge.
                self.scr.addstr(y, x, words.fit(text, max(0, cols - x - (1 if y == rows - 1 else 0))), attr)
            except self.curses.error:
                pass

    def lines(self, y, x, mark, text, attr):
        """One line of a page from row y, wrapped at the window's edge under its own start (past its marker);
        returns the row after it."""
        cols = self.scr.getmaxyx()[1]
        room = max(20, cols - x - len(mark) - 2)
        # Words kept whole, measured by the columns they take; a path longer than the room is cut where it must be.
        parts = words.wrap(text, room) or [""]
        for i, part in enumerate(parts):
            self.put(y, x, (mark if i == 0 else " " * len(mark)) + part, attr)
            y += 1
        return y

    def draw(self):
        """The whole page, as the answers stand now."""
        curses, scr, a, page = self.curses, self.scr, self.a, self.page
        scr.erase()
        rows, cols = scr.getmaxyx()
        if cols < MIN_COLUMNS or rows < MIN_LINES:
            self.put(0, 0, tr("Make the window at least %d x %d to see the setup.") % (MIN_COLUMNS, MIN_LINES))
            scr.refresh()
            return
        # The title row: the setup, the step, and every page's short name, this one in brackets.
        self.put(0, 1, tr("openDMT3 server setup"), curses.A_BOLD)
        self.put(0, cols - 16, tr("step %2d of %2d") % (self.at + 1, len(self.ordered)))
        x = 1
        # Every page's name when they fit across; else the others by their numbers, this one by its name, so the page
        # one is on stays in sight (at 80 columns the names ran past the edge, the last pages' with them).
        names = [tr(p.name) for p in self.ordered]
        if sum(words.columns(name) + 3 for name in names) > cols - 1:
            names = [name if i == self.at else str(i + 1) for i, name in enumerate(names)]
        for i, p in enumerate(self.ordered):
            name = "[%s]" % names[i] if i == self.at else " %s " % names[i]
            self.put(1, x, name, curses.A_REVERSE if i == self.at else (curses.A_DIM if i > self.at else 0))
            x += words.columns(name) + 1
        self.put(2, 0, "-" * (cols - 1), curses.A_DIM)
        self.put(3, 1, tr(page.title), curses.A_BOLD)
        y = 5
        body = page.body(a, self.env)
        for text, tone in body:
            y = self.lines(y, 1, marker(tone), text, self.tones.get(tone, 0))
        y += 1 if body else 0
        # The fields: a choice's options, a line to type in; the one in focus marked with ">".
        fields = [f for f in page.fields(a, self.env) if f.shown(a)]
        self.focus = min(self.focus, max(0, len(fields) - 1))
        cursor = None
        for i, field in enumerate(fields):
            mine = i == self.focus
            if isinstance(field, Choice):
                self.put(y, 1, ("> " if mine else "  ") + tr(field.label) + ":", curses.A_BOLD if mine else 0)
                y += 1
                for value, said in field.options():
                    picked = value == getattr(a, field.attr)
                    self.put(y, 3, ("(*) " if picked else "( ) ") + said, curses.A_BOLD if picked else 0)
                    y += 1
            else:
                value = getattr(a, field.attr)
                shown = "*" * len(value) if field.secret else value
                # The label in a column of 9 (Hangul counted as the two columns it takes).
                label = ("> " if mine else "  ") + words.pad(tr(field.label) + ":", 9)
                room = cols - words.columns(label) - 4
                # A long path shows its end, where the typing is.
                shown = shown if words.columns(shown) <= room else "..." + words.tail(shown, room - 3)
                self.put(y, 1, label, curses.A_BOLD if mine else 0)
                self.put(y, 2 + words.columns(label), shown + " ", curses.A_UNDERLINE)
                if mine:
                    cursor = (y, 2 + words.columns(label) + words.columns(shown))
                y += 1
        # What the answer means, under a line of its own.
        preview = page.preview(a, self.env)
        if preview:
            y += 1
            self.put(y, 1, tr("What this means:"), curses.A_DIM)
            y += 1
            for text, tone in preview:
                y = self.lines(y, 3, marker(tone), text, self.tones.get(tone, 0))
        if self.error:
            self.put(rows - 3, 1, "!!  " + self.error, self.tones["bad"], foot=True)
        # The keys, at the bottom.
        if isinstance(page, Done):
            enter = tr("Enter  close")
        elif isinstance(page, Progress) and a.failed:
            enter = tr("Enter  try again   Ctrl-C  quit")
        elif isinstance(page, Docker) and a.docker is not None and blocking(a.docker):
            enter = tr("Enter  check again   Ctrl-C  quit")
        else:
            enter = tr("Enter  next   Ctrl-C  quit")
        keys = (tr("Esc  back   ") if page.can_back(a) and self.at else "") + enter
        if page.keys:
            keys = tr(page.keys) + "   " + keys
        self.put(rows - 2, 0, "-" * (cols - 1), curses.A_DIM, foot=True)
        self.put(rows - 1, 1, keys, curses.A_DIM, foot=True)
        if cursor:
            try:
                curses.curs_set(1)
                scr.move(*cursor)
            except curses.error:
                pass
        else:
            try:
                curses.curs_set(0)
            except curses.error:
                pass
        scr.refresh()
        self.write_capture()

    def write_capture(self):
        """The screen as drawn, as text, to the capture folder (DMT3_WIZARD_CAPTURE), one file a page."""
        if not self.capture:
            return
        rows, cols = self.scr.getmaxyx()
        lines = []
        for y in range(rows):
            raw = self.scr.instr(y, 0, cols)
            lines.append(raw.decode("utf-8", "replace").rstrip())
        name = "%02d-%s.txt" % (self.at + 1, self.page.name.lower())
        with open(os.path.join(self.capture, name), "w", encoding="utf-8") as f:
            f.write("\n".join(lines).rstrip("\n") + "\n")

    def keyname(self, ch):
        """A key as a name: enter, esc, up, down, tab, backtab, backspace, the letter itself, or None."""
        curses = self.curses
        names = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_BTAB: "backtab",
                 curses.KEY_BACKSPACE: "backspace", curses.KEY_ENTER: "enter", curses.KEY_RESIZE: "resize"}
        if isinstance(ch, str):
            return {"\n": "enter", "\r": "enter", "\x1b": "esc", "\t": "tab", "\x7f": "backspace", "\x08": "backspace",
                    "\x15": "clear"}.get(ch, ch if ch.isprintable() else None)
        return names.get(ch)

    def run(self):
        """Draw, wait for a key, act, until the last page is left; returns the exit code. A page's slow look-up (and
        the setup itself) runs on a worker thread once the typing stops, so the keys keep working; the screen is drawn
        again as it finishes and, while it runs, a few times a second (the setup's lines as they change)."""
        self.scr.timeout(100)
        self.worker, self.dirty = None, False
        self.draw()
        while True:
            page = self.page
            if self.worker is not None and not self.worker.is_alive():
                # A look-up finished: its answer is on the page now.
                self.worker = None
                self.draw()
                if isinstance(page, Progress) and self.a.done:
                    # The setup went through: on to what to do next, after a moment to see the last line.
                    time.sleep(1.5)
                    self.go(step(self.at, self.ordered, self.a))
                    self.draw()
            if self.worker is None:
                look = page.pending(self.a, self.env)
                if look and (time.monotonic() - self.last_key > IDLE or isinstance(page, Progress)):
                    if isinstance(page, Progress):
                        # The setup marks each line as it goes; the loop below draws it.
                        page.redraw = self.mark_dirty
                    self.worker = threading.Thread(target=self.guarded(look), daemon=True)
                    self.worker.start()
                    continue
            try:
                ch = self.scr.get_wch()
            except self.curses.error:
                # No key this tenth of a second: draw what changed meanwhile.
                if self.dirty:
                    self.dirty = False
                    self.draw()
                continue
            self.last_key = time.monotonic()
            k = self.keyname(ch)
            if k is None:
                continue
            if self.act(k) == "quit":
                return 0
            self.draw()

    def mark_dirty(self):
        """Asked from the worker: draw again on the next tick (curses is drawn from this thread only)."""
        self.dirty = True

    def guarded(self, look):
        """A look-up that cannot end the wizard: what it raises is said on the page, as one line."""
        def runner():
            try:
                look()
            except Exception as e:  # noqa: BLE001  (shown, not raised, on a thread no one waits for)
                self.error = "%s: %s" % (type(e).__name__, str(e).strip().splitlines()[0] if str(e).strip() else "")
                if isinstance(self.page, Progress):
                    # (Said in the system's language where it is shown: Progress.preview.)
                    self.a.failed = "the step that was running"
            self.dirty = True
        return runner

    def act(self, k):
        """One key on the page; "quit" when the last page is left."""
        a, page = self.a, self.page
        fields = [f for f in page.fields(a, self.env) if f.shown(a)]
        field = fields[self.focus] if fields else None
        self.error = ""
        if k == "resize":
            return None
        if k == "esc":
            if page.can_back(a) and self.at:
                self.go(step(self.at, self.ordered, a, forward=False))
            return None
        if k == "enter":
            if page.again(a):
                # Looked at anew on the next idle moment (as r does on the Docker page).
                return None
            error = page.leave(a, self.env)
            if error:
                self.error = error
                return None
            if isinstance(page, Done):
                return "quit"
            self.go(step(self.at, self.ordered, a))
            return None
        if isinstance(page, Confirm) and k in CHANGE:
            self.go(next(i for i, p in enumerate(self.ordered) if isinstance(p, CHANGE[k])))
            return None
        if isinstance(field, Choice) and k in ("up", "down"):
            options = [value for value, _ in field.options()]
            if options:
                current = getattr(a, field.attr)
                at = options.index(current) if current in options else 0
                setattr(a, field.attr, options[(at + (1 if k == "down" else -1)) % len(options)])
            return None
        if page.key(a, self.env, k):
            return None
        if k in ("tab", "backtab", "up", "down") and fields:
            if k == "tab" and isinstance(field, Text) and field.paths:
                done, matches = complete(getattr(a, field.attr))
                if done != getattr(a, field.attr):
                    setattr(a, field.attr, done)
                    return None
                if len(matches) > 1:
                    self.error = tr("More than one: ") + "  ".join(matches[:6])
                    return None
            # Tab, Up and Down move between the page's boxes.
            self.focus = (self.focus + (-1 if k in ("backtab", "up") else 1)) % len(fields)
            return None
        if isinstance(field, Text):
            value = getattr(a, field.attr)
            if k == "backspace":
                setattr(a, field.attr, value[:-1])
            elif k == "clear":
                setattr(a, field.attr, "")
            elif len(k) == 1:
                setattr(a, field.attr, value + k)
        return None

    def go(self, at):
        """To another page, its first box in focus, and nothing said of the last one: what was wrong on a page is its
        own (Enter pressed while the setup ran left "still running" on the Done page once the setup went on to it by
        itself)."""
        self.at, self.focus, self.error = at, 0, ""


def can_draw():
    """True when this terminal can draw the pages: curses there, a terminal it knows, and room enough."""
    if os.environ.get("TERM", "dumb") in ("dumb", ""):
        return False
    # Only whether it is there (Windows' Python has none).
    if importlib.util.find_spec("curses") is None:
        return False
    room = os.get_terminal_size(sys.stdout.fileno()) if sys.stdout.isatty() else None
    return bool(room) and room.columns >= MIN_COLUMNS and room.lines >= MIN_LINES


def run(env):
    """The wizard: drawn with curses when the terminal can, as plain prompts otherwise. Returns the exit code."""
    capture = os.environ.get("DMT3_WIZARD_CAPTURE")
    if capture:
        os.makedirs(capture, exist_ok=True)
    if not can_draw():
        return run_plain(env)
    import curses
    import locale
    try:
        # The terminal's own locale for curses, so a wide letter (the Korean words) is drawn as itself.
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        # A locale this system does not have: its English draws all the same.
        pass
    # Esc goes back at once, not after curses' own wait for a longer key.
    os.environ.setdefault("ESCDELAY", "25")
    a = answers_for(env)
    try:
        code = curses.wrapper(lambda scr: Screen(scr, env, a, capture).run())
    except KeyboardInterrupt:
        print(tr("Setup stopped."))
        return 1
    if a.done:
        # The page closes with the screen; what to keep is said once more where it stays.
        chosen = a.address or "127.0.0.1"
        print(tr("The site: %s%s") % (site("127.0.0.1", a), "" if host_of(chosen).startswith("127.") else
                                      tr(" (from other PCs: %s)") % site(chosen, a)))
        if not a.accounts:
            # The password made for the owner once more where it stays; one they typed is never shown back.
            print(tr("Admin %s, %s") % (a.admin.strip().upper(), tr("with the password you typed") if a.password else
                                        tr("password %s") % (a.made_password or tr("(see the setup's log)"))))
    return code
