"""The launcher window, laid out as OpenDMTQ's launcher is: the column down the left with the mark and the version, the
menu, and at its foot the status line, Save a report and PLAY; beside it the page (its head, the title over the
section's shards, then its cards, scrolling together).

Slow work (checking the game folder, rewriting archives, reading song discs, update checks) runs on worker
threads; they hand results back through a queue the window empties every 50 ms, because Tk may only be touched
from the thread that created it.
"""

import logging
import queue
import threading
import time
import tkinter as tk

from PIL import ImageTk

from opendmt3.core import safety
from opendmt3.core import game as g
from opendmt3.client import actions, art, collecting, hosting, i18n, still, theme, updates, widgets
# Where the window goes: plain numbers, importable without Tk (and so tested where Tk is missing).
from opendmt3.client.window_room import title_bar_height, window_box, work_area

log = logging.getLogger("opendmt3.launcher")

# How long Check again is seen at work at least (seconds): the answer is often there sooner than the eye.
CHECK_SEEN = 0.4
# The menu, top to bottom.
NAV = ("play", "screen", "sound", "controls", "game", "online", "records", "help", "about")
# The page head (logical pixels): the title and the line under it over the section's shards (PLAY's discs at its right),
# at the window's top beside the menu column, scrolling with the page. As tall as its words need, as the
# site's own heads are, never less than the title's room: a line under the title of one line leaves the cards that much
# higher (PLAY after a session of two cleared stages shows whole in a window of the game's 5:3 shape at the launcher's
# width, 1180x708, with Windows' fonts, as the README's first picture shows it).
HEAD_LEAST = 96
# The room under the line of words, to the head's foot.
HEAD_FOOT = 16
# The room over a page's first card, from the head's bright rule to the card's edge, and under its last one once the page
# is scrolled to its foot (logical pixels): two lines a few pixels apart read as one drawn twice.
HEAD_ROOM, FOOT = 20, 20
# The page's margin either side of its column of cards (logical pixels): the column starts where the head's title does.
PAGE_MARGIN = 32
# Where the title stands in the head and where the line under it starts (left edge and baseline, left edge and top).
TITLE_AT, SUB_AT = (32, 60), (32, 78)
# The room under the column's foot (PLAY, the guide's buttons) to the window's edge, the gap over PLAY, and PLAY's
# slab's height (logical pixels), as OpenDMTQ's column has them.
FOOT_UNDER, OVER_PLAY, PLAY_HEIGHT = 20, 14, 50


# Where a long word is best broken: after these (a path's or an address's parts).
BREAK_AFTER = "/\\.:-_?&="


def break_long_words(font, text, width):
    """`text` with each word wider than `width` pixels (an address, a path) broken over lines, after a slash, a dot or
    a colon where one is near the line's end, else where the line is full: Tk wraps a label only at spaces, and the
    menu column's status line is narrow, so such a word would run past its edge, cut."""
    if width <= 0:
        return text
    lines = []
    for line in text.split("\n"):
        words = []
        for word in line.split(" "):
            pieces = []
            while font.measure(word) > width:
                # The longest start of the word that fits (one character at the least, so it always moves on).
                cut = 1
                while cut < len(word) and font.measure(word[:cut + 1]) <= width:
                    cut += 1
                # Back to just after a break character in its last third, when there is one.
                near = max((i + 1 for i in range(cut * 2 // 3, cut) if word[i] in BREAK_AFTER), default=cut)
                pieces.append(word[:near])
                word = word[near:]
            pieces.append(word)
            words.append("\n".join(pieces))
        lines.append(" ".join(words))
    return "\n".join(lines)


# The last session's cleared stages kept for PLAY's LAST GAME card: it lists three, and more where the window is tall
# (pages/play.py's plays_shown: at 1600 x 1000 three lines used the page's top half alone).
PLAYS_KEPT = 6
# What is kept of each: what PLAY's last game shows (pages/common.play_line).
PLAY_SHOWN = ("title", "pattern", "mode_name", "score", "combo", "rank", "trophy")

# The status line's most lines at the column's foot: the menu above keeps the room for them whatever the line says, so it
# never moves when a message comes or goes; a longer line ends in "…" (the log has it).
STATUS_LINES = 3
# How long the foot says that a change is saved (milliseconds).
SAVED_SEEN = 2500


def clip_lines(font, text, width, most=STATUS_LINES):
    """`text` wrapped at `width` pixels as Tk wraps it (at spaces; a long word already broken by break_long_words),
    kept to `most` lines, the last one ending in "…" when there was more."""
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            trial = (line + " " + word) if line else word
            if line and font.measure(trial) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    if len(lines) <= most:
        return "\n".join(lines)
    last = lines[most - 1]
    while last and font.measure(last + "…") > width:
        last = last[:-1]
    return "\n".join(lines[:most - 1] + [last.rstrip() + "…"])


class LauncherApp:
    """The whole launcher: owns the Tk root, the remembered state and the game session."""

    def __init__(self, state, root=None):
        # The launcher's own window: never on a real screen from a test.
        safety.refuse_windows_in_tests("the launcher window")
        self.state = state
        # Fonts must be registered before Tk measures any text.
        theme.register_fonts()
        self.root = root or tk.Tk()
        self.root.title("openDMT3")
        self.root.configure(bg=theme.BG)
        # A failed action in the window is said in the launcher's own dialog (Tk would print it nowhere).
        self.root.report_callback_exception = self._callback_failed
        self._telling_failure = False
        # The mark in the title bar and on the taskbar, not Tk's feather.
        from opendmt3.client import dialogs
        dialogs.set_icon(self.root)
        self.tasks = queue.Queue()      # functions from worker threads, run on the Tk thread
        # Pictures freed on a worker thread would call Tk from it: this thread collects instead (collecting.py).
        self.collector = collecting.OnThisThread()
        self.session = None             # the running game, while it runs
        self.discs = None               # song discs from the player's archives (None: not read yet)
        self.checks = None              # the last ready check (None: being made)
        self.checks_shown = None        # the last one's answer, which the pages show until the next one's (None: none yet)
        self.check_key = None           # the Check again pressed, and when, until its answer is shown
        self.page = "play"              # the page on show
        self.busy = False               # PLAY is getting the folder ready
        self.status_text, self.status_tone = "", "normal"
        self.saved_job = None                 # the timer of the foot's "Saved" (say_saved)
        self.saying_saved = False             # the foot's line is that "Saved"
        self.under_saved = None               # the game's line it stands over, while one runs
        self.status_sticky = False            # a message the ready check must not replace (an update's outcome)
        self.status_from_check = False        # the foot's line says how the ready check stands (set_status)
        self._header_job = None
        self.host = hosting.BuiltinServer(lan=state.lan)   # the server for playing on this PC, started at PLAY
        self.quit_after_game = False          # the window was closed while the game ran
        self.dialog = None                    # the dialog on show (dialogs.py), while one is
        self.then = None                      # what main() runs once the window is gone (removing openDMT3)
        self.removing = False                 # the game's files are going back to remove openDMT3
        self.guide = None                     # the first-start guide, while it is on show
        self.server_open = None               # the server whose folded card Change opened (ONLINE's sign-in line)
        self.admin_opening = False            # ONLINE's Admin pages under way (one opening at a time)
        self.reached = None                   # the other server answered the last time (None: not asked yet)
        self.main_buttons = []                # the page's main buttons (pages.main_button), lit while PLAY is not
        self.folder_look = None               # what the folder in use is (client/intake.py), for the Game page
        self.game_list = None                 # the Game page's list of folders to change to, while it is open
        self.awaited = {}                     # what the window's first picture waits for (_show)
        # The whole window kept as it looks while it is made again (another language, the guide's end).
        self.still = still.still_of(self.root)
        self._setup_fonts()
        self._size_window()
        # The window is seen once its first page is drawn.
        curtain = still.Curtain(self.root)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(50, self._pump)
        self.show()
        self.still.then(curtain.lift)
        self._update_outcome()
        if self.state.mode == "this_pc" and self.state.lan:
            # Open to the other PCs on this network: the server runs while the launcher is open, not only at PLAY.
            threading.Thread(target=self._start_home_server, daemon=True, name="lan").start()
        self.read_song_list_ahead()

    def read_song_list_ahead(self):
        """Playing on this PC with a game folder chosen: the server's song list is read now, apart from the window,
        so the first PLAY does not wait for it (it waits only for what is left of it)."""
        if self.state.mode == "this_pc" and self.state.game_folder:
            self.host.import_catalog_soon(self.state.game_folder)

    def _start_home_server(self):
        try:
            self.host.start()
        except Exception as e:  # noqa: BLE001  (shown, never swallowed)
            log.exception("the server for the other PCs did not start")
            self.post(lambda e=e: self.set_status(self.words("status.error", error=self.words.error(e)), "bad"))

    # --------------------------------------------------------------------------------------- frame

    def _setup_fonts(self):
        """Fonts, words and DPI scale for the current language (a language change rebuilds them)."""
        self.scale = theme.scale_of(self.root)
        self.words = i18n.Words(self.state.language)
        self.fonts = theme.Fonts(self.root, self.state.language)
        self.ui = widgets.Ui(self.root, self.fonts, self.scale, self.words)
        widgets.style_ttk(self.ui)

    def _size_window(self):
        """1180x760 at 100 % scaling, never more than 92 % of the room windows have (on Windows the work area: the
        screen less the taskbar, the title bar counted too), centred across it and a third of the way down."""
        px = self.ui.px
        w, h, x, y = window_box(work_area(self.root), title_bar_height(), px(1180), px(760))
        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.root.minsize(min(px(960), w), min(px(640), h))

    def show(self):
        """Build the guide on a first start, else the launcher itself."""
        self.still.change(self._show)

    def _show(self):
        for child in self.root.winfo_children():
            child.destroy()
        if not self.state.guide_done:
            from opendmt3.client import guide
            self.guide = guide.Guide(self)
            self.guide.build()
            return
        # The launcher's own pages: the guide is done with.
        self.guide = None
        self._build_main()
        self.go(self.page)
        # The window shows with its check's answer and its discs when they come soon enough, not one after another.
        if self.checks is None:
            self.awaited["checks"] = self.still.wait()
        if self.page == "play" and self.discs is None and self.state.game_folder:
            self.awaited["discs"] = self.still.wait()
        self.refresh_checks()
        self.load_discs()

    def _build_main(self):
        ui, px, w = self.ui, self.ui.px, self.words
        from opendmt3.client import pages
        # ---- the column down the left: the mark and the version, then the menu, as OpenDMTQ's launcher has it (each
        # name as its page's title)
        self.rail = self.make_rail(self.root, nav=[(key, pages.TITLES[key]) for key in NAV], on_nav=self.go)
        # ---- the page beside it: its head and its cards, scrolling together
        self.body = self.make_page(self.root)
        # The head is drawn again for a new width, once a drag settles (the first width draws it at once).
        self.body.on_width = lambda width: self._queue_header(now=self.body.canvas.head_picture is None)
        # ---- the column's foot, made after the page so that Tab goes the menu, the page, then the foot (Tk's Tab
        # follows the order things were made in): what is going on, a report, then PLAY
        foot = self.make_foot(self.rail)
        # The line's room is always its most lines', the words at its foot: nothing over or under it moves, and nothing is
        # drawn again, when a longer message comes and goes (each setting changed says it is saved).
        line = self.fonts.small.metrics("linespace")
        status = tk.Frame(foot, bg=theme.BAR, height=STATUS_LINES * line)
        status.pack(side="top", fill="x")
        # The lamp before the line: quiet metal while there is nothing to say, lit in the colour of what happened (the
        # NET lamp's green while it says the launcher is ready). It stands on the middle of the line's first row,
        # however many rows the line wraps to.
        self.status_lamp = widgets.Lamp(status, ui, theme.MUTED, lit="quiet", bg=theme.BAR)
        self.status_drop = max(0, (line - self.status_lamp.opendmt3_picture.height + 1) // 2)
        # The line wraps at the column's room after the lamp: a long error (a path) takes more rows, never a cut.
        wrap = self.rail.inner_width() - self.status_lamp.opendmt3_picture.width - px(8)
        # No room of its own round the words (Tk's 1 px either side by default): a line as wide as the wrap fits the
        # label's box exactly, never a pixel past it.
        self.status_label = tk.Label(status, text="", font=self.fonts.small, fg=theme.MUTED, bg=theme.BAR,
                                     justify="left", anchor="w", wraplength=wrap, padx=0, pady=0, bd=0)
        self.status_label.place(x=self.status_lamp.opendmt3_picture.width + px(8), rely=1.0, anchor="sw", width=wrap)
        # A report for whoever helps, a quiet link under the line, its words in the line's own column after the lamp
        # (its keyboard ring's width in from there); the HELP page's Tools has it too, with its hint.
        under = tk.Frame(foot, bg=theme.BAR)
        under.pack(side="top", fill="x", pady=(px(4), 0))
        self.report_link = widgets.link(under, ui, w("bottom.report"), self.save_report, fg=theme.MUTED, bg=theme.BAR,
                                        chevron=False)
        self.report_link.configure(font=self.fonts.small)
        ring = int(self.report_link.cget("highlightthickness"))
        self.report_link.pack(side="left", anchor="w", padx=(self.status_lamp.opendmt3_picture.width + px(8) - ring, 0))
        # The cabinet's lamps with their words at the row's right end, as the game shows them in its own corner: NET
        # lit while the server it plays on is there (signed in to another server, or this PC's server running), ID CARD
        # lit while a player's card goes in at PLAY. Off: black glass and grey words.
        self.cabinet_lamps = {}
        for key in ("card", "net"):
            lamp = tk.Label(under, bg=theme.BAR, bd=0, padx=0, pady=0, highlightthickness=0)
            lamp.pack(side="right", padx=(px(8), 0))
            self.cabinet_lamps[key] = lamp
        # PLAY under it all, as wide as the column holds.
        self.play_button = self._make_play(foot)
        self.play_button.pack(side="top", anchor="w", pady=(px(OVER_PLAY), 0))
        self._paint_status()

    def make_rail(self, parent, nav=(), on_nav=None, steps=()):
        """The column down the window's left (widgets.Rail): openDMT3's lockup with LAUNCHER and the version (art.brand),
        then the menu, or the guide's steps."""
        rail = widgets.Rail(parent, self.ui, art.brand(self.scale, updates.shown_version()), nav=nav, on_nav=on_nav,
                            steps=steps)
        rail.pack(side="left", fill="y")
        return rail

    def make_page(self, parent):
        """The page area beside the column: its head at the window's top, then its cards (widgets.ScrollArea)."""
        page = widgets.ScrollArea(parent, self.ui)
        page.pack(side="left", fill="both", expand=True)
        return page

    def make_foot(self, rail):
        """The column's foot (the status, a report and PLAY, or the guide's Skip, Back and Next): a frame of the
        window's own placed over the column's foot, so that Tab reaches it after the page (Tk's Tab follows the order
        things were made in); the column's menu keeps clear of it (widgets.Rail.fit)."""
        px = self.ui.px
        foot = tk.Frame(self.root, bg=theme.BAR)
        foot.place(in_=rail, x=px(widgets.Rail.EDGE), rely=1.0, y=-px(FOOT_UNDER), anchor="sw",
                   width=rail.inner_width())
        # The room under it, for the column's measure of what is left for the menu.
        foot.opendmt3_under = px(FOOT_UNDER)
        rail.set_foot(foot)
        return foot

    def play_size(self, rail):
        """PLAY's slab (pixels): as wide as the column `rail` holds."""
        return rail.inner_width(), self.ui.px(PLAY_HEIGHT)

    # -------------------------------------------------------------------------------------- PLAY

    def _make_play(self, parent):
        """PLAY: the angular blue slab, its word in the game's wide letters."""
        # Its size, and its pictures by look, each drawn the first time that look shows (_play_image): a start shows
        # one or two of the five, and drawing all five took 36 ms of the start at 200 %.
        self._play_size = self.play_size(self.rail)
        self._play_pictures, self._play_images = {}, {}
        # The keyboard reaches it too, as OpenDMTQ's PLAY: Tab turns its edge cyan, Enter or Space presses it.
        button = tk.Label(parent, image=self._play_image("normal"), text=self.words("bottom.play"),
                          compound="center", font=self.fonts.display_big, fg=theme.TEXT, bg=theme.BAR,
                          cursor="hand2", bd=0, padx=0, pady=0, takefocus=1, highlightthickness=0)
        button.focused = False

        def keyboard(on):
            button.focused = on
            self._paint_play()

        button.bind("<FocusIn>", lambda e: keyboard(True))
        button.bind("<FocusOut>", lambda e: keyboard(False))
        button.bind("<Enter>", lambda e: self._paint_play("hover"))
        button.bind("<Leave>", lambda e: self._paint_play())
        button.bind("<Button-1>", lambda e: self._paint_play("pressed"))
        button.bind("<ButtonRelease-1>", lambda e: self.play())
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            button.bind(key, lambda e: self.play())
        return button

    def _play_image(self, look, focused=False):
        """PLAY's Tk image in `look` (normal, hover, pressed, disabled, playing), with the keyboard on it or not, its
        picture drawn the first time it shows so; art.play_button keeps it for a window made again (another language, the
        guide's end)."""
        state, look = look, (look, focused)
        if look not in self._play_images:
            picture = art.play_button(*self._play_size, state=state, focus=max(1, self.ui.px(2)) if focused else 0)
            # The picture for a dialog's view of the window (snapshot.py), the Tk image for the label: both kept here,
            # as Tk drops an image the moment Python forgets it.
            self._play_pictures[look] = picture
            self._play_images[look] = ImageTk.PhotoImage(picture, master=self.root)
        return self._play_images[look]

    def _paint_play(self, mouse=None):
        """The button's look follows the state first (busy, playing), then the mouse."""
        if not hasattr(self, "play_button") or not self.play_button.winfo_exists():
            # The guide is on show: its own foot has its PLAY.
            return
        if self.session is not None and self.session.running():
            look, text = "playing", self.words("bottom.playing")
        elif self.busy or not self.ready():
            look, text = "disabled", self.words("bottom.play")
        else:
            look, text = mouse or "normal", self.words("bottom.play")
        # The look's image first (drawn now if it never showed), then its picture for a dialog's view of the window.
        focused = self.play_button.focused
        image = self._play_image(look, focused)
        self.play_button.opendmt3_picture = self._play_pictures[(look, focused)]
        self.play_button.configure(image=image, text=text,
                                   fg=theme.TEXT if look not in ("disabled", "playing") else theme.FAINT,
                                   cursor="hand2" if look not in ("disabled", "playing") else "arrow")
        # One lit main action on the screen, as OpenDMTQ's launcher has it: a page's main button (Connect, Sign in,
        # Add a player, the launcher's update) is quiet beside a lit PLAY, and lit while PLAY waits, when it is the
        # next thing to do.
        kind = "secondary" if self.play_lit() else "primary"
        for button in self.main_buttons:
            if button.winfo_exists():
                button.set_kind(kind)

    def play_lit(self):
        """True while PLAY can be pressed (lit), so that a page's main button stays quiet beside it."""
        return not (self.busy or (self.session is not None and self.session.running()) or not self.ready())

    def ready(self):
        """True when nothing blocks PLAY (a folder, a supported client, the game closed)."""
        if not self.checks:
            return bool(self.state.game_folder)
        return actions.can_play(self.checks)

    def play(self):
        """Get the folder in line with the choices on a worker thread, then start the game."""
        if self.busy or (self.session is not None and self.session.running()):
            return
        if not self.ready():
            self.set_status(self.why_not_ready(), self.not_ready_tone())
            self._paint_play()
            return
        self.busy = True
        self._paint_play()
        self.set_status(self.words("status.starting"), "normal")
        # What PLAY is doing, in the launcher's own progress look, until the game starts or PLAY stops.
        from opendmt3.client import getting_ready
        self.getting_ready = getting_ready.Shown(self)

        def at(step):
            self.set_status(self.words("status.preparing", step=self._step_name(step)), "normal")
            if self.getting_ready is not None:
                self.getting_ready.at(step)

        # The line the game's start says when the server gave a new card since the last PLAY (None: the same card).
        self.new_card = None

        def card_changed(end):
            # Kept for _started: the line that says the game is open says so too.
            self.new_card = end

        def work():
            try:
                # Asked for here, off the window's thread: another server is asked for the card at every PLAY (a new
                # one there is taken by itself, card_changed noting it).
                card = actions.card_for(self.state, self.host, told=card_changed)
                if self.state.mode == "server":
                    # The server answered with the card: NET is lit for what it knows now.
                    self.post(lambda: self.server_reached(True))
                session = actions.play(self.state, report=lambda step: self.post(lambda: at(step)),
                                       host=self.host, card=card)
                self.post(lambda: self._started(session))
            except actions.SignedOut:
                log.info("the server no longer takes the sign-in")
                self.post(self._signed_out)
            except Exception as e:  # noqa: BLE001  (any failure is shown, never swallowed)
                log.exception("PLAY failed")
                # Python forgets e when the except block ends; the message is taken now, the window shows it later.
                self.post(lambda error=e: self._failed(error))

        threading.Thread(target=work, daemon=True, name="play").start()

    def why_not_ready(self):
        """Why PLAY cannot go, as the status line says it: no folder chosen yet, or the first line of the ready check
        that stops it, in its own words (never a pointer to another part of the window, nor to the page one is on).
        On PLAY, where the check is on screen, a failure is not said twice: the short form points at it."""
        if not self.state.game_folder:
            return self.words("status.choose_folder.here" if self.page == "game" else "status.choose_folder")
        stopping = actions.blocking(self.checks or [])
        if stopping and stopping[0].key == "remote" and self.page == "online":
            # On the page where the sign-in is: what is missing, never a pointer to the page one is on.
            return self.words("status.sign_in")
        if stopping and self.page == "play" and actions.failing(stopping[0]):
            return self.words("status.fix_check")
        return actions.why_not(stopping[0], self.words) if stopping else self.words("status.choose_folder")

    def not_ready_tone(self):
        """The foot's tone for a PLAY that cannot go: the check line's (pink for what went wrong, amber for what is
        still to do), so one failure has one colour on the screen."""
        stopping = actions.blocking(self.checks or [])
        return "bad" if stopping and actions.failing(stopping[0]) else "warn"

    def _step_name(self, step):
        from opendmt3.client import getting_ready
        return getting_ready.phase_words(self.words, step)

    def _ready_shown(self):
        """PLAY's progress look goes (the game started, or PLAY stopped and says why)."""
        if getattr(self, "getting_ready", None) is not None:
            self.getting_ready.close()
            self.getting_ready = None

    def _callback_failed(self, kind, value, tb):
        """An error nothing caught in a click or a timer: logged with its traceback, and said in a dialog of the
        launcher's own (one at a time); the window goes on."""
        log.error("a window action failed", exc_info=(kind, value, tb))
        if self._telling_failure or not self.root.winfo_exists():
            return
        self._telling_failure = True
        try:
            # A page that was being made when it went wrong: the window as far as it came, not the picture over it.
            self.still.give_up()
            from opendmt3.client import dialogs
            w = self.words
            # The action it stopped, named by the key that started it (its words, without a trailing "..."); the
            # error's own text goes to the log and the report, never in English under Korean.
            action = (getattr(self.ui, "last_action", None) or "").rstrip(".…").strip()
            # Said once: a later failure names its own key, or none.
            self.ui.last_action = None
            message = w("crash.action.named", action=action) if action else w("crash.action.message")
            dialogs.tell(self, "error", w("crash.action.title"), message, w("crash.action.detail"))
        except Exception:  # noqa: BLE001  (the log has it; a second failure is not told again)
            log.exception("could not tell a failed window action")
        finally:
            self._telling_failure = False

    def players(self):
        """The built-in server's accounts, on a connection for this (the window's) thread."""
        return self.host.accounts()

    def player_rows(self):
        """Every player on this PC, for the pages' lists (HostingError, worded, when the database cannot be read)."""
        return self.host.player_rows()

    def _started(self, session):
        self._ready_shown()
        self.busy = False
        self.session = session
        # PLAY holds the playing mutex from its start (actions.play): the installer refuses while it is held, and so
        # does another launcher's PLAY; _watch lets it go when the game closes. A new card the server gave since the
        # last PLAY is said on the same line, once.
        new_card, self.new_card = getattr(self, "new_card", None), None
        self.set_status(self.words("status.playing.new_card", end=new_card) if new_card
                        else self.words("status.playing"), "ok")
        self._paint_play()
        # Out of the way while the game has the screen; it comes back when the game closes.
        self.root.iconify()
        self.root.after(1000, self._watch)

    def _watch(self):
        if self.session is not None and self.session.running():
            self.root.after(1000, self._watch)
            return
        from opendmt3.client import playing
        playing.release()
        record = actions.finish(self.state, self.session)
        started = self.session.started
        self.state.save()
        self.session = None
        self._collect_plays(started)
        if self.quit_after_game:
            # The window was closed while the game ran; the server stayed for the game, and now both go.
            self.host.stop()
            self.root.destroy()
            return
        minutes = record["seconds"] // 60
        span = self.words("common.minutes", m=minutes) if minutes else self.words("common.seconds", s=record["seconds"])
        crashed = record["crashed"]
        self.set_status(self.words("status.crashed") if crashed else self.words("status.ended", time=span),
                        "bad" if crashed else "ok")
        self.refresh_checks()
        # The pages that say what the last game did: PLAY (its stages), Sound (the steps its sound went in). Made before
        # the window is back on the screen, which then shows them at once.
        try:
            if self.page in ("play", "sound"):
                self.go(self.page)
        finally:
            # Back in any case: what went wrong is said in it.
            self.root.deiconify()

    def _collect_plays(self, since):
        """The stages cleared in the session that just ended, for the PLAY page (on a worker thread)."""
        state = self.state

        def work():
            plays = []
            try:
                if state.mode == "this_pc" and state.player:
                    from opendmt3.server.services import profile
                    accounts, records = self.host.accounts(), self.host.records()
                    try:
                        row = accounts.by_login(state.player)
                        rows = records.recent(row["id"], PLAYS_KEPT, since=since) if row else []
                    finally:
                        accounts.db.close()
                        records.db.close()
                    songs = self.host.catalog()
                    plays = [profile.play(songs, r) for r in rows]
                elif state.mode == "server" and state.remote and state.remote.get("token"):
                    from opendmt3.client import remote
                    plays = [p for p in remote.plays(state.server_url, state.remote["token"])
                             if p["at"] >= since][:PLAYS_KEPT]
                # What the page shows of them, and no more: they are kept in the launcher's settings.
                plays = [{key: p.get(key) for key in PLAY_SHOWN} for p in plays]
            except Exception as e:  # noqa: BLE001  (the session's line still shows without its plays)
                log.exception("could not read the session's plays")
                if getattr(e, "code", None) == "sign_in":
                    # The server no longer takes the sign-in: forgotten, as everywhere a call is refused so.
                    self.post(self.token_refused)
            self.post(lambda: self._plays_collected(plays))

        threading.Thread(target=work, daemon=True, name="plays").start()

    def _plays_collected(self, plays):
        if self.state.last_session is not None:
            self.state.last_session["plays"] = plays
            self.state.save()
        if self.page == "play":
            self.go("play")

    def set_lan(self, on):
        """Online's switch: open this PC's server to the other PCs on its network (it then runs while the launcher
        is open), or back to this PC only. A running server starts again on the new address."""
        self.state.lan = bool(on)
        self.state.save()
        self.set_status(self.words("online.home.opening" if on else "online.home.closing"), "normal")

        def work():
            try:
                if self.host.running:
                    self.host.stop()
                self.host.lan = self.state.lan
                if self.state.lan and self.state.mode == "this_pc":
                    self.host.start()
            except Exception as e:  # noqa: BLE001  (shown, never swallowed)
                log.exception("opening the server to the other PCs failed")
                self.post(lambda e=e: self.set_status(self.words("status.error", error=self.words.error(e)), "bad"))
                return
            # Open with no address to reach it at is said as it is, in the colour of something to look at.
            reached = bool(self.host.addresses()) if self.state.lan else True
            said = ("online.home.open.done" if reached else "online.home.open.no_address") if self.state.lan \
                else "online.home.closed"
            self.post(lambda: (self.set_status(self.words(said), "ok" if reached else "warn"),
                               self.page == "online" and self.go("online")))

        threading.Thread(target=work, daemon=True, name="lan").start()

    def open_records(self):
        """PLAY's [My records]: the chosen player's page on this PC's site, signed in, in the browser."""
        self.set_status(self.words("play.records.opening"), "normal")

        def work():
            try:
                # Starting the server and site can take a moment: never on the window's thread.
                actions.open_link(actions.records_link(self.state, self.host))
            except Exception as e:  # noqa: BLE001  (shown, never swallowed)
                log.exception("opening the records failed")
                self.post(lambda e=e: self.set_status(self.words("status.error", error=self.words.error(e)), "bad"))
                return
            self.post(lambda: self.set_status(self.words("play.records.opened"), "ok"))

        threading.Thread(target=work, daemon=True, name="records").start()

    def open_admin(self, key=None):
        """ONLINE's Admin pages: this PC's server's admin site, signed in as its admin, in the browser. One opening at a
        time: a press while one is under way does nothing, and the key (`key`) shows it works meanwhile."""
        if self.admin_opening:
            return
        self.admin_opening = True
        if key is not None:
            key.busy(True)
        self.set_status(self.words("online.admin.opening"), "normal")

        def done(said, tone):
            self.admin_opening = False
            if key is not None and key.winfo_exists():
                key.busy(False)
            self.set_status(said, tone)

        def work():
            try:
                # Starting the server and its sites can take a moment: never on the window's thread.
                link, made = actions.admin_link(self.state, self.host)
                actions.open_link(link)
            except Exception as e:  # noqa: BLE001  (shown, never swallowed)
                log.exception("opening the admin pages failed")
                self.post(lambda e=e: done(self.words("status.error", error=self.words.error(e)), "bad"))
                return
            # A player made the server's admin just now is said, once (it happens once): never a silent change.
            said = self.words("online.admin.made", login_id=made) if made else self.words("online.admin.opened")
            self.post(lambda: done(said, "ok"))

        threading.Thread(target=work, daemon=True, name="admin").start()

    def restart(self):
        """The launcher started again (a repair put back its own files): the new one waits for this one to end, and
        this window closes as at a close (the settings saved, this PC's server stopped)."""
        actions.start_again()
        self.close()

    def player_changed(self):
        """Who plays changed on ONLINE's Players card (picked, added, deleted): the cabinet's lamps and the ready
        check follow at once, not at the next line of the status, and an earlier failure leaves the foot."""
        self._paint_cabinet_lamps()
        if self.status_tone == "bad":
            self.status_tone = "normal"
        self.refresh_checks()

    def _failed(self, error):
        self._ready_shown()
        self.busy = False
        self.set_status(self.words("status.error", error=self.words.error(error)), "bad")
        if actions.unreachable(error):
            # The server did not answer: NET goes out and the check says it (refresh_checks follows).
            self.reached = False
            self._paint_cabinet_lamps()
        self.refresh_checks()

    def _signed_out(self):
        """Another server stopped taking the sign-in at PLAY: forget it, and send the player to sign in again."""
        self._ready_shown()
        self.busy = False
        self.token_refused()

    def token_refused(self):
        """Another server answered a call with "sign in again" (the connection test, RECORDS, the song list, PLAY): the
        sign-in it no longer takes is forgotten (its card and token; the ID stays for the sign-in form), the status
        line says so, and PLAY says why it cannot start; the page on show is drawn again in that state (ONLINE's
        sign-in card gives way to its form). False when there was no sign-in to forget."""
        if not (self.state.remote or {}).get("token"):
            return False
        log.info("the server no longer takes the sign-in: forgotten")
        actions.forget_sign_in(self.state)
        self.state.save()
        self.set_status(self.words("status.signed_out"), "warn")
        self.refresh_checks()
        self._paint_play()
        return True

    def _update_outcome(self):
        """Say whether the update handed to Velopack at the last close went in (a silent update says nothing)."""
        from opendmt3.client import updates
        try:
            outcome = updates.outcome()
        except Exception:  # noqa: BLE001  (a note that cannot be read is no reason to stop the launcher)
            log.exception("could not read the update note")
            return
        if outcome is None:
            return
        self.status_sticky = True
        if outcome[0] == "updated":
            self.set_status(self.words("status.updated", v=outcome[1]), "ok")
        else:
            log.warning("the update to %s did not go in (this is %s)", outcome[1], outcome[2])
            self.set_status(self.words("status.not_updated", v=outcome[1], now=outcome[2]), "warn")

    # ----------------------------------------------------------------------------------- pages

    def go(self, page):
        """Show a page: its name lit in the menu, its head (title and line) and its cards. The page on show already is
        made again where it stands: scrolled to where it was, the keyboard on the control it was on."""
        if page != self.page:
            # The menu's name lit at once, under the press; the page when it is finished.
            self.rail.set_current(page)
            self.body.still.change(lambda: self._make(page))
        else:
            self.body.keep_place(lambda: self._make(page))

    def _make(self, page):
        """The page's widgets, made in the place of the ones there."""
        from opendmt3.client import pages
        moved = page != self.page
        if moved:
            # The server's card opened by Change on ONLINE folds again once the page is left.
            self.server_open = None
        self.page = page
        # The page's widgets take its section's colour.
        self.ui.use_section(page)
        self.rail.set_current(page)
        # The page's main buttons are made again with it (pages.main_button).
        self.main_buttons = []
        for child in self.body.inner.winfo_children():
            child.destroy()
        content = tk.Frame(self.body.inner, bg=theme.BG)
        content.pack(fill="both", expand=True, padx=self.ui.px(PAGE_MARGIN), pady=(self.ui.px(HEAD_ROOM), self.ui.px(FOOT)))
        if moved and self.status_tone in ("ok", "bad"):
            # Another page: an earlier action's result (done, or failed) leaves the foot, which says how PLAY stands; a
            # line about how things stand stays, and the page may say its own. While the check is still being made, its
            # answer takes the line's place (_checked).
            self.status_from_check = True
            self._status_from_checks()
        pages.BUILDERS[page](self, content)
        # One column for the names of the page's settings, as wide as the widest in either language and of the rows a
        # choice brings, so the controls stand on one line as rows come and go (OpenDMTQ's pages do the same).
        widgets.fit_names(content, self.ui, pages.rows_that_come(page) + pages.group_names(page))
        self.body.to_top()
        # The page's head in the same turn as the page: the stage is kept from the last head at this size
        # (art.stage_ground).
        self._queue_header(now=True)
        # The status line's sign-in sentence says it as this page needs it (ONLINE is where the sign-in is).
        if self.status_text in (self.words("status.sign_in_first"), self.words("status.sign_in")):
            self.set_status(self.why_not_ready(), self.not_ready_tone())

    def content_width(self):
        """The width of the page's column of cards (inside the page's margins), or 0 before the window is laid out:
        the width a page's pair of groups decides by when it is made (pages.Pair)."""
        inner = self.body.inner.winfo_width()
        return max(0, inner - 2 * self.ui.px(PAGE_MARGIN)) if inner > 1 else 0

    def go_to_setting(self, page, name):
        """Show `page` with its setting row called `name` in view and the keyboard on its control (HELP's lines lead
        to the setting they name)."""
        self.go(page)
        # Once the page has its layout: a row's place is known then.
        self.body.still.then(lambda: self._to_setting(name))

    def _to_setting(self, name):
        """The setting row called `name` in view and the keyboard on its control."""
        self.root.update_idletasks()
        found, rows = [self.body.inner], []
        while found:
            widget = found.pop(0)
            if name in getattr(widget, "opendmt3_names", ()):
                rows.append(widget)
            found.extend(widget.winfo_children())
        if rows:
            self.body.show(rows[0], self.ui.px(14))
            control = getattr(rows[0], "control", None)
            if control is not None and str(control.cget("takefocus")) not in ("", "0"):
                control.focus_set()

    def _status_from_checks(self):
        """The foot as the ready check stands now, an earlier action's result gone (not while PLAY works or the game
        runs, nor over a line that must stay)."""
        if self.busy or (self.session and self.session.running()) or self.status_sticky or self.checks is None:
            return
        if not self.state.game_folder:
            self.set_status(self.why_not_ready(), "warn", from_check=True)
        elif not self.ready():
            self.set_status(self.why_not_ready(), self.not_ready_tone(), from_check=True)
        else:
            self.set_status(self.words("status.ready"), "ready")

    def redraw(self, page):
        """The page on show drawn again for a choice that adds or takes rows, or an answer that came (go)."""
        if self.page == page:
            self.go(page)

    def _queue_header(self, now=False):
        """Draw the page's head again: at once (`now`: a page switch, the PLAY page's discs, the area's first width), or
        once the size settles (a drag fires many resize events: drawn 90 ms after the last)."""
        if self._header_job is not None:
            self.root.after_cancel(self._header_job)
            self._header_job = None
        if now:
            self._draw_header()
            return
        self._header_job = self.root.after(90, self._draw_header)

    def _draw_header(self):
        from opendmt3.client import pages
        self._header_job = None
        if not hasattr(self, "body") or not self.body.winfo_exists() or getattr(self, "guide", None) is not None:
            # The guide is on show; it draws its own heads.
            return
        width = self.body.canvas.winfo_width()
        if width < 50:
            return
        px = self.ui.px
        discs = self.discs if (self.page == "play" and self.discs) else ()
        title, sub = pages.HEADERS[self.page](self)
        colours = theme.section_colours(self.page)
        # The line under the title, as wide as the room the discs and the brightest shards leave it.
        sub_width = max(px(300), int(width * 0.52))
        # The title is part of the picture: chrome letters, the TECHNIKA 3 logo's blue 3 on PLAY.
        # Every page has the same stage (art.stage_ground), its section's colour in it: one composition, not a new
        # scatter of shards on each page.
        picture = art.header(width, self.head_height(sub, sub_width), discs, colours=colours, title=title,
                             title_tail="3" if title.endswith(" 3") else None, scale=self.scale, title_at=TITLE_AT)
        self.body.set_head(picture, sub, (px(SUB_AT[0]), px(SUB_AT[1])), sub_width)

    def head_height(self, sub, sub_width):
        """A page head's height in pixels: the title's room, and the line under it as many lines as it wraps to at
        `sub_width` (as the canvas wraps it), with the room under it; never less than the title's own room."""
        from opendmt3.client import snapshot
        px = self.ui.px
        lines = len(snapshot.wrap(self.fonts.head_info, sub, sub_width)) if sub else 0
        return max(px(HEAD_LEAST), px(SUB_AT[1]) + lines * self.fonts.head_info.metrics("linespace") + px(HEAD_FOOT))

    # ------------------------------------------------------------------------------ background

    def post(self, fn):
        """Run fn on the Tk thread (the only thread that may touch the window)."""
        self.tasks.put(fn)

    def _pump(self):
        """Run what the worker threads handed over. One failing task is logged and the rest still run: without
        this the window would stop taking results for good (PLAY stuck as busy, nothing shown)."""
        while True:
            try:
                task = self.tasks.get_nowait()
            except queue.Empty:
                break
            try:
                task()
            except Exception:  # noqa: BLE001
                log.exception("a task for the window failed")
        # The garbage the workers and the pages left, freed here where Tk may be called.
        self.collector.tick()
        self.root.after(50, self._pump)

    def _database_problem(self):
        """The error when this PC's players' database cannot be opened (playing on this PC), else None: the check, the
        foot and ONLINE's forms follow it."""
        if self.state.mode != "this_pc":
            return None
        try:
            store = self.players()
        except hosting.HostingError as e:
            return e
        store.db.close()
        return None

    def server_reached(self, reached):
        """Whether the other server answered the last time it was asked (a sign-in, PLAY's card, RECORDS, the
        connection test): the NET lamp, the ready check and PLAY follow what the launcher knows, at once."""
        if reached == self.reached:
            return
        self.reached = reached
        self._paint_cabinet_lamps()
        self.refresh_checks()

    def refresh_checks(self):
        """Make the ready check again on a worker thread; the PLAY page and button follow it."""
        self.checks = None

        def work():
            try:
                checks = actions.readiness(self.state, reached=self.reached, database=self._database_problem())
            except Exception as e:  # noqa: BLE001
                log.exception("ready check failed")
                # Said under the line in its own words (the player's language when the error has them).
                checks = [actions.Check("folder", False, str(e), page="game", error=e)]
            self.post(lambda: self._checked(checks))

        threading.Thread(target=work, daemon=True, name="check").start()

    def check_again(self, key):
        """Check again, pressed (`key`): the key works until the answer is there, long enough to be seen (the answer may
        be the same as before, and then nothing else on the page changes)."""
        key.busy(True)
        self.check_key = key, time.monotonic()
        self.refresh_checks()

    def _check_answered(self):
        """The key of the Check again pressed, itself again once it was seen at work."""
        if self.check_key is None:
            return
        key, since = self.check_key
        left = CHECK_SEEN - (time.monotonic() - since)
        if left > 0:
            self.root.after(int(1000 * left) + 1, self._check_answered)
            return
        self.check_key = None
        if key.winfo_exists():
            key.busy(False)

    def _checked(self, checks):
        self.checks = self.checks_shown = checks
        self._check_answered()
        # The lamps follow what the check found (ID CARD goes out while the players cannot be read).
        self._paint_cabinet_lamps()
        # Not over a "Saved", which says how PLAY stands once it was read (_saved_seen).
        if not self.busy and not self.saying_saved and not (self.session and self.session.running()):
            if not self.state.game_folder:
                self.set_status(self.why_not_ready(), self.not_ready_tone(), from_check=True)
            elif not self.ready():
                self.set_status(self.why_not_ready(), self.not_ready_tone(), from_check=True)
            elif (self.status_from_check or self.status_tone not in ("ok", "bad")) and not self.status_sticky:
                # Ready: a line that said why it was not goes with it (a server that answers
                # again), as any line that is no action's result.
                self.set_status(self.words("status.ready"), "ready")
        self._paint_play()
        # The PLAY page, the HELP page and the guide's last step each show the check when they are on screen.
        from opendmt3.client import pages
        pages.refresh_checks(self)
        if self.guide is not None:
            # The guide's last step: its PLAY follows the check.
            self.guide.checks_changed()
        self._came("checks")

    def load_discs(self):
        """Read a few song discs from the player's archives for the PLAY header (once per folder)."""
        if self.discs is not None or not self.state.game_folder:
            return

        def work():
            try:
                discs = art.read_discs(self.state.game())
            except g.GameError:
                discs = []
            self.post(lambda: self._discs_loaded(discs))

        threading.Thread(target=work, daemon=True, name="discs").start()

    def _came(self, what):
        """What the window's first picture waits for is there (_show)."""
        self.awaited.pop(what, lambda: None)()

    def _discs_loaded(self, discs):
        self.discs = discs
        if self.page == "play":
            # The discs as soon as they are read.
            self._queue_header(now=True)
        elif self.page == "game":
            # The Game page's card shows three of them.
            self.go("game")
        self._came("discs")

    # ---------------------------------------------------------------------------------- status

    def set_status(self, text, tone="normal", from_check=False):
        """The foot's line. `from_check`: it says how the ready check stands (why PLAY cannot go), so the check's
        next answer replaces it, whatever its tone; any other line is an action's result, which stays until the next
        action or another page."""
        self.status_text, self.status_tone, self.status_from_check = text, tone, from_check
        self.saying_saved = False
        self._paint_status()

    def _paint_status(self):
        if not hasattr(self, "status_label") or not self.status_label.winfo_exists():
            return
        colour = {"normal": theme.MUTED, "ready": theme.NET, "ok": theme.NET, "warn": theme.AMBER,
                  "bad": theme.PINK}[self.status_tone]
        self.status_lamp.show(colour, lit="quiet" if self.status_tone == "normal" else True)
        self._paint_cabinet_lamps()
        # Tk wraps only at spaces: a word wider than the column's line (an address, a path) is broken in it first; then
        # the line keeps to its three lines (the menu above keeps their room: widgets.Rail.fit).
        wrap = int(str(self.status_label.cget("wraplength")))
        shown = clip_lines(self.fonts.small, break_long_words(self.fonts.small, self.status_text, wrap), wrap)
        # The words in the hints' ink while there is nothing to report (ready is the usual state, its lamp says it).
        self.status_label.configure(text=shown, fg=theme.MUTED if self.status_tone in ("normal", "ready") else theme.TEXT)
        self.status_lamp.place(x=0, rely=1.0, anchor="nw", y=self.status_drop - self.status_label.winfo_reqheight())

    def cabinet_lamp_states(self):
        """Which of the cabinet's lamps are lit: NET while the server the game plays on is there (signed in to another
        server, or this PC's own server running), ID CARD while a player's card goes in at PLAY."""
        state = self.state
        if state.mode == "server":
            signed = bool(state.remote and state.remote.get("card"))
            # NET only while the server answered the last time it was asked (or has not been asked since).
            return {"net": signed and self.reached is not False, "card": signed}
        if state.mode == "this_pc":
            # No card goes in while this PC's players cannot be read (the ready check's database line).
            unreadable = any(c.key == "database" and not c.ok for c in getattr(self, "checks", None) or [])
            return {"net": bool(getattr(self, "host", None) and self.host.running),
                    "card": bool(state.player) and not unreadable}
        return {"net": False, "card": False}

    def _paint_cabinet_lamps(self):
        lamps = getattr(self, "cabinet_lamps", None)
        if not lamps:
            return
        words = {"net": "NET", "card": "ID CARD"}
        for key, lit in self.cabinet_lamp_states().items():
            label = lamps[key]
            if not label.winfo_exists() or getattr(label, "lit", None) == lit:
                continue
            picture = art.lamp_chip(words[key], key, lit, self.ui.scale)
            label.image = ImageTk.PhotoImage(picture, master=label)
            # A dialog draws the window behind it from the widgets (snapshot.py): the lamp as it looks now; the words
            # ride along for the tests and screen readers' sake.
            label.opendmt3_picture, label.words, label.lit = picture, words[key], lit
            label.configure(image=label.image)

    # ------------------------------------------------------------------------------- changes

    def changed(self, name, value):
        """A setting changed on a page: remember it, and check the folder against it again."""
        self.state.set_value(name, value)
        self.state.save()
        self.say_saved()
        self.refresh_checks()

    def say_saved(self, said="status.saved"):
        """The foot says a change is saved, long enough to be read: the check made after each one answers at once, and its
        words took these away before they were seen. Another change meanwhile only makes it longer. The lamp stays as it
        was."""
        if not self.saying_saved:
            # The game's line (a new card's number in it, perhaps) comes back.
            running = self.session and self.session.running()
            self.under_saved = (self.status_text, self.status_tone) if running else None
        # A start's word about an update has been there to read until now.
        self.status_sticky = False
        self.set_status(self.words(said), "ready" if self.ready() else "normal")
        self.saying_saved = True
        if self.saved_job is not None:
            self.root.after_cancel(self.saved_job)
        self.saved_job = self.root.after(SAVED_SEEN, self._saved_seen)

    def _saved_seen(self):
        self.saved_job = None
        if not self.saying_saved:
            # Something else was said meanwhile.
            return
        if self.busy:
            # PLAY gets the game ready, and says its own next step over this; if it says none, how things stand comes after it.
            self.saved_job = self.root.after(SAVED_SEEN, self._saved_seen)
            return
        self.saying_saved = False
        if self.session and self.session.running():
            # Changed while the game runs, whose line it was.
            self.set_status(*(self.under_saved or (self.words("status.playing"), "ok")))
        else:
            # How PLAY stands again; while the check is still being made, its answer takes the line's place (_checked).
            self._status_from_checks()

    def set_unlock(self, on):
        self.state.unlock = bool(on)
        self.state.save()
        self.say_saved()
        self.refresh_checks()

    def set_language(self, language):
        """Switch the words and fonts: the whole window is rebuilt in the other language. "system" follows Windows'
        display language again (the state keeps no choice then)."""
        self.state.language = None if language == "system" else language
        self.state.save()
        self._setup_fonts()
        self.show()
        if self.guide is None:
            # In the new language, over what the foot still said in the old one.
            self.say_saved("status.saved.now")

    def set_folder(self, folder):
        self.state.game_folder = folder
        # What the last check said was of another folder.
        self.discs = self.checks_shown = None
        self.state.save()
        self.refresh_checks()
        self.load_discs()
        self.read_song_list_ahead()

    def save_report(self):
        """Write a report zip to the Desktop (or the home folder) and say where it is."""
        import os
        from opendmt3.client import report, shortcuts
        # Windows' own desktop folder (it may be moved to OneDrive or another drive), else the home folder.
        target = shortcuts.desktop()
        if not os.path.isdir(target):
            target = os.path.expanduser("~")
        try:
            path = report.make(self.state, target)
            # The file's name in the narrow foot (a whole path wrapped in the middle of a name); the
            # log has the whole path.
            log.info("the report is %s", path)
            self.set_status(self.words("help.report.done", path=os.path.basename(path)), "ok")
        except OSError as e:
            # The system's reason as words (errors.say), never Python's "[Errno 28] ..." form.
            log.warning("the report could not be saved", exc_info=True)
            self.set_status(self.words("status.error", error=self.words.error(e)), "bad")

    def close(self):
        """Close the launcher. A game playing on this PC keeps its server: the launcher hides until the game ends."""
        if self.removing:
            # The game's files are going back (Help, Uninstall): stopping now would leave them half done. The
            # window closes by itself in a moment, when the work hands over to the uninstall.
            return
        if self.dialog is not None:
            # Closing the window answers an open question with Cancel.
            self.dialog.close(self.dialog.cancel_value)
        self.state.save()
        if self.session is not None and self.session.running() and self.host.running:
            self.quit_after_game = True
            self.root.withdraw()
            return
        self.host.stop()
        # No window, no pump: Python collects by itself again.
        self.collector.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()
