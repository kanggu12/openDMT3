"""Dialogs drawn inside the launcher's window, in the shape of the game's own popups.

The game asks and tells in a panel over its dimmed screen, its title on a tab hanging from the panel's top edge.
The launcher does the same instead of Windows' message boxes: the window behind is blurred and dimmed (drawn from
its widgets by snapshot.py, so nothing is read from the screen), and the tab and the main button take the colour
of what the dialog is about: pink to remove something for good, amber for a big change PLAY can redo, blue to
tell. Buttons say what they do. Esc cancels, Enter presses the button with the keyboard's ring, Tab and the arrow
keys move that ring.

ask() and tell() wait for the answer like a message box. A window of its own (when the launcher cannot open, so
there is no window to draw over) comes from standalone().
"""

import logging
import re
import sys
import tkinter as tk

from PIL import Image, ImageTk

from opendmt3.core import safety
from opendmt3.client import art, snapshot, theme, widgets
from opendmt3.client.still import Curtain, animations, still_of

log = logging.getLogger("opendmt3.launcher")

# Each kind: its colour (the stripes along the track of work under way), its tab (top and bottom of the gradient;
# dark words on it) and the look of its main button (art.BUTTON_LOOKS). The colours by meaning: the
# main key is always blue, as openDMT3's own parts are; the tab carries the tone: blue for a step, amber for something
# to look at before going on (a question that changes or removes something), pink only for what went wrong. A question
# that removes something for good ("danger") starts on Cancel.
KINDS = {
    "danger": {"accent": theme.AMBER, "tab": ("#ffcd70", "#f5a52a"), "button": "info"},
    "warn": {"accent": theme.AMBER, "tab": ("#ffcd70", "#f5a52a"), "button": "info"},
    "info": {"accent": theme.BLUE_HI, "tab": ("#8fb0ff", "#5b8cff"), "button": "info"},
    "error": {"accent": theme.PINK, "tab": ("#ff7ab8", "#f0388f"), "button": "info"},
}

# Sizes in pixels at 100 % scaling.
WIDTH = 464         # the panel, when the window has room
MARGIN = 24         # the least room between the panel and the window's edge
PAD = 38            # inside the panel, left and right of the text
TAB = 30            # the title tab's height
SLANT = 14          # how far the tab's sides lean in
BUTTON = 34         # a button's height: a page's key's (widgets.Button.HEIGHTS), one role one size everywhere
BUTTON_MIN = 88     # a button's least width: a page's key's (widgets.Button.LEAST)
GAP = 12            # between two buttons
HEAD = 52           # a window of its own: its header (the lockup, minimize and close) over the dialog
HEAD_MARK = 112     # the lockup's width in that header (its label, no version: too small a DMT3 for one)
RISE = 14           # how far the panel rises as it appears
FRAMES = 8          # the rise, one frame every 16 ms


def path_breaks(font, text, width):
    """`text` with a line break inside each word wider than `width` (a path has no spaces), after one of its folders'
    separators: a path then breaks between its folders, never inside a name that fits on a line."""
    lines = []
    for line in text.split("\n"):
        words = []
        for word in line.split(" "):
            if font.measure(word) <= width:
                words.append(word)
                continue
            # The separator stays at the end of the part before it.
            parts = re.split(r"(?<=[\\/])", word)
            chunks, chunk = [], ""
            for part in parts:
                if chunk and font.measure(chunk + part) > width:
                    chunks.append(chunk)
                    chunk = part
                else:
                    chunk += part
            chunks.append(chunk)
            words.append("\n".join(chunks))
        lines.append(" ".join(words))
    return "\n".join(lines)


def balanced_width(font, text, width):
    """The narrowest wrap width that keeps `text` on as few lines as `width` does, so the lines come out even and
    no word is left alone on the last one (as the web's text-wrap: pretty)."""
    def lines(w):
        return len(snapshot.wrap(font, text, w))
    count = lines(width)
    if count <= 1:
        return width
    # Never narrower than the longest word (a path has no spaces: Tk would cut it between letters), a Korean phrase
    # held by its no-break spaces counted as one (Tk never breaks it: i18n.keep_phrases).
    longest = max([font.measure(word) for word in re.split(r"[ \n]+", text) if word] or [0])
    low, high = min(width, max(width // 2, longest + 4)), width
    while low < high:
        mid = (low + high) // 2
        if lines(mid) <= count:
            high = mid
        else:
            low = mid + 1
    # A few pixels of room: Tk measures a line the same way, but never wraps one that fits exactly.
    return min(width, low + 4)



def widgets_side():
    """A page key's room either side of its words (widgets.Button.SIDES), in logical pixels."""
    return widgets.Button.SIDES["normal"]

class Dialog:
    """One dialog over `root`. buttons: [(words, value, look)]; `default` has the ring at first; `cancel` is the
    value Esc, closing the window or a rebuild of the window give. `window` draws the scene behind for a size
    (the launcher's own window by default)."""

    def __init__(self, root, ui, kind, title, message, detail=None, buttons=(), default=0, cancel=None,
                 window=None, on_close=None, progress=False, field=None, link=None, status=None, field_error=None):
        self.root, self.ui = root, ui
        self.style = KINDS[kind]
        self.title, self.message, self.detail = title, message, detail
        self.buttons = list(buttons)
        # A text field in the panel (a password: its words hidden), whose words the main button takes (value), and what
        # is wrong with what was typed there last, under it (the problem's lamp, then the words).
        self.field, self.value, self._entry, self.field_error = field, "", None, field_error
        # Where Tab stops in the dialog's field (its words, then a password's Show key), so that Tab and Shift+Tab go
        # round inside the dialog: never to the page under it (_trap_field).
        self._field_stops = []
        # A line under the words that does something when clicked: (words, function), Another folder... and the like.
        self.link = link
        # Work under way that knows how far it is: the share done (None: not known yet, the light sweeps) and a line
        # under the track (what is done, the time left), the first one drawn with the dialog itself.
        self.fraction, self.status = None, status or ""
        self.focus, self.hover, self.pressed = default, None, None
        self.cancel_value, self.result, self.closed = cancel, cancel, False
        self.window = window or (lambda width, height: snapshot.render(self.root))
        self.on_close = on_close
        # A dialog for work under way shows a moving light along a track where the buttons would be.
        self.progress = progress
        self.done = tk.BooleanVar(root, False)
        self.size = None
        self.generation = 0
        self._jobs = set()
        self._resize_job = None
        self._before = root.focus_get()
        # In a window of its own (window_root), the dialog fills the room under the window's header; in the
        # launcher's window, the whole window.
        self.area = getattr(root, "opendmt3_body", None) or root
        # The keys of that header (minimize, close), which Tab reaches past the dialog's last button, and the ring on
        # the dialog's buttons only while the keyboard is in the dialog.
        self.keys = getattr(root, "opendmt3_keys", None) or []
        self.ring = True
        if self.keys:
            root.opendmt3_dialog = self
        self.canvas = tk.Canvas(self.area, highlightthickness=0, bd=0, bg=theme.BG, takefocus=1)
        # Left out of the window's picture: the dialog never draws itself behind itself.
        self.canvas.opendmt3_skip = True
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        # Above every other widget of the window (a Canvas's own lift() moves items, not the widget).
        tk.Misc.tkraise(self.canvas)
        self._bind()
        root.update_idletasks()
        self._draw(rise=animations())
        curtain = getattr(root, "opendmt3_curtain", None)
        if curtain is not None:
            # A window of its own, seen with its first dialog drawn in it.
            curtain.lift()
        self._take_input()

    # --------------------------------------------------------------------------------------------- drawing

    def _layout(self, width, height):
        """Where everything goes, in the panel's own pixels; the text items are made here to measure them."""
        px, fonts, c = self.ui.px, self.ui.fonts, self.canvas
        panel_w = max(px(280), min(px(WIDTH), width - 2 * px(MARGIN)))
        text_w = panel_w - 2 * px(PAD)
        tab_words = self.tab_words()
        tab_w = min(panel_w - 2 * px(20), fonts.tab_font(tab_words).measure(tab_words) + 2 * px(26) + 2 * px(SLANT))
        # The question stands right under its tab: nothing between the two.
        y = px(TAB) + px(30)
        # A path wider than the panel breaks between its folders (path_breaks), then the lines are evened out.
        words = path_breaks(fonts.dialog_title, self.message, text_w)
        message = c.create_text(panel_w // 2, y, text=words, font=fonts.dialog_title, fill=theme.TEXT,
                                width=balanced_width(fonts.dialog_title, words, text_w), justify="center",
                                anchor="n", tags=("card", "words"))
        y = c.bbox(message)[3]
        detail = None
        if self.detail:
            y += px(9)
            words = path_breaks(fonts.body, self.detail, text_w)
            detail = c.create_text(panel_w // 2, y, text=words, font=fonts.body, fill=theme.MUTED,
                                   width=balanced_width(fonts.body, words, text_w), justify="center",
                                   anchor="n", tags=("card", "words"))
            y = c.bbox(detail)[3]
        link = None
        if self.link:
            # The link right under the words it is about, in the section's light.
            y += px(10)
            link = c.create_text(panel_w // 2, y, text=self.link[0] + " \u203a", font=fonts.body_bold,
                                 fill=self.style["accent"], anchor="n", tags=("card", "words", "link"))
            y = c.bbox(link)[3]
        field = None
        if self.field:
            from opendmt3.client import widgets
            y += px(16)
            height = px(widgets.Field.HEIGHTS["md"])
            field = (px(PAD), y, panel_w - 2 * px(PAD), height)
            y += height
            if self.field_error:
                # What is wrong with the last try, right under the field: the problem's small lamp and the words in
                # the pink that reads, from the field's left edge.
                y += px(6)
                lamp = art.lamp(theme.PINK, True, self.ui.scale, (9, 7))
                self._error_lamp = ImageTk.PhotoImage(lamp, master=c)
                words = c.create_text(px(PAD) + lamp.width + px(8), y, text=self.field_error, font=fonts.small,
                                      fill=theme.BAD_INK, anchor="nw", width=text_w - lamp.width - px(8),
                                      tags=("card", "words", "field_error"))
                line = fonts.small.metrics("linespace")
                # Raised with the words over the panel's picture, which is drawn after the layout (by its own tag:
                # "words" are text items, which layout_problems reads).
                c.create_image(px(PAD), y + (line - lamp.height) // 2, image=self._error_lamp, anchor="nw",
                               tags=("card", "field_error"))
                y = c.bbox(words)[3]
        y += px(28)
        if self.progress:
            track = (px(PAD), y + px(BUTTON) // 2 - px(3), panel_w - px(PAD), y + px(BUTTON) // 2 + px(3))
            y += px(BUTTON)
            status = None
            if self.status or self.fraction is not None:
                # What is done and the time left, small under the track.
                status = c.create_text(panel_w // 2, y - px(6), text=self.status or " ", font=fonts.small,
                                       fill=theme.MUTED, anchor="n", tags=("card", "words", "status"))
                y = c.bbox(status)[3] + px(6)
            y += px(22)
            buttons, button_w = [], 0
            if self.buttons:
                buttons, button_w = self._button_row(panel_w, y)
                y += px(BUTTON) + px(28)
            self._tab_room = tab_w - 2 * px(SLANT)
            return {"panel": (panel_w, y), "tab": (tab_w, tab_words), "message": message, "detail": detail,
                    "buttons": buttons, "button_w": button_w, "track": track, "field": field, "link": link}
        buttons, button_w = self._button_row(panel_w, y)
        y += px(BUTTON) + px(28)
        self._tab_room = tab_w - 2 * px(SLANT)
        return {"panel": (panel_w, y), "tab": (tab_w, tab_words), "message": message, "detail": detail,
                "buttons": buttons, "button_w": button_w, "field": field, "link": link}

    def _button_row(self, panel_w, y):
        """The buttons side by side, centred, at height y: each one's left top and width, and the widest width. Each
        as wide as a page's key with its words is (one room either side of the words, the same least width: a key of
        one role is one size on every page and dialog); where they do not fit the panel, all of them less by the same
        share (the check says so then)."""
        px, fonts = self.ui.px, self.ui.fonts
        count = len(self.buttons)
        # The buttons lean: their words keep clear of both slopes, by a page key's room and half the lean.
        sides = 2 * (px(widgets_side()) + int(px(BUTTON) * art.LEAN) // 2)
        needs = [max(px(BUTTON_MIN), fonts.dialog_button.measure(b[0]) + sides) for b in self.buttons]
        room = panel_w - 2 * px(22)
        gaps = (count - 1) * px(GAP)
        widths = list(needs)
        if sum(widths) + gaps > room:
            widths = [n * (room - gaps) // max(1, sum(needs)) for n in needs]
        row_w = sum(widths) + gaps
        row, x = [], (panel_w - row_w) // 2
        for width in widths:
            row.append((x, y, width))
            x += width + px(GAP)
        return row, max(widths or [0])

    def _draw(self, rise=False):
        """Draw the whole dialog for the canvas's present size (again after the window is resized)."""
        c, px, scale = self.canvas, self.ui.px, self.ui.scale
        width, height = max(1, self.area.winfo_width()), max(1, self.area.winfo_height())
        self.size = (width, height)
        # A rise still running belongs to the old drawing: it stops moving anything.
        self.generation += 1
        c.delete("all")
        lay = self._layout(width, height)
        panel_w, panel_h = lay["panel"]
        # A little above the middle, where a reader looks first; never off the top.
        x0, y0 = (width - panel_w) // 2, max(px(12), int((height - panel_h) * 0.44))
        behind = self.window(width, height)
        if behind.size != (width, height):
            behind = behind.resize((width, height))
        box = (x0, y0, panel_w, panel_h)
        scene, soft = art.dialog_scene(behind, box, scale)
        tab_w, tab_words = lay["tab"]
        panel = art.dialog_panel(soft, box, (tab_w, px(TAB), px(SLANT)) + self.style["tab"], scale, scene)
        self._scene, self._panel = ImageTk.PhotoImage(scene, master=c), ImageTk.PhotoImage(panel, master=c)
        c.create_image(0, 0, image=self._scene, anchor="nw", tags=("scene",))
        c.create_image(0, 0, image=self._panel, anchor="nw", tags=("card", "panel"))
        # The tab's words with their ink in its middle (widgets.ink_top), as a key's are.
        tab_font = self.ui.fonts.tab_font(tab_words)
        c.create_text(panel_w / 2.0, widgets.ink_top(c, tab_font, tab_words, 0, px(TAB)), text=tab_words,
                      font=tab_font, fill=theme.INK, anchor="n", tags=("card", "words"))
        # The buttons: one picture for each look, drawn over the panel's own pixels.
        margin = max(5, int(round(6 * scale)))
        self._images, self._items, self._boxes = [], [], []
        for i, ((words, _value, look), (bx, by, bw)) in enumerate(zip(self.buttons, lay["buttons"])):
            under = panel.crop((bx - margin, by - margin, bx + bw + margin, by + px(BUTTON) + margin))
            images = {(state, ring): ImageTk.PhotoImage(
                art.button_face(under.size, margin, look, state, ring, scale, under=under), master=c)
                for state in ("normal", "hover", "pressed") for ring in (False, True)}
            tag = "button%d" % i
            picture = c.create_image(bx - margin, by - margin, image=images[("normal", False)], anchor="nw",
                                     tags=("card", tag))
            # The words' ink band in the key's middle, as a page's key has it (widgets.ink_top).
            top = widgets.ink_top(c, self.ui.fonts.dialog_button, words, by, px(BUTTON))
            c.create_text(bx + bw / 2.0, top, text=words, font=self.ui.fonts.dialog_button, anchor="n",
                          fill=art.BUTTON_LOOKS[look]["text"], tags=("card", tag, "words"))
            self._images.append(images)
            self._items.append(picture)
            self._boxes.append((bx, by, bx + bw, by + px(BUTTON)))
            for event, handler in (("<Enter>", self._enter), ("<Leave>", self._leave),
                                   ("<ButtonPress-1>", self._press), ("<ButtonRelease-1>", self._release)):
                c.tag_bind(tag, event, lambda e, i=i, h=handler: h(i, e))
        if lay.get("track"):
            self._track(lay["track"])
        if lay.get("link") is not None:
            c.tag_bind("link", "<Enter>", lambda e: c.configure(cursor="hand2"))
            c.tag_bind("link", "<Leave>", lambda e: c.configure(cursor=""))
            c.tag_bind("link", "<ButtonRelease-1>", lambda e: self.link[1]())
        if lay.get("field") is not None:
            self._place_field(lay["field"])
        c.tag_raise("words")
        # The error's lamp beside its words, over the panel's picture as they are.
        c.tag_raise("field_error")
        self.origin = (x0, y0)
        self.panel_size = (panel_w, panel_h)
        c.move("card", x0, y0)
        for i in range(len(self.buttons)):
            self._paint(i)
        if rise:
            c.move("card", 0, px(RISE))
            self._rise(self.generation, 0, px(RISE))

    def _place_field(self, box):
        """The text field, a real Tk field over the panel (its words typed, hidden for a password)."""
        from opendmt3.client import widgets
        x, y, width, height = box
        if self._entry is None or not self._entry.winfo_exists():
            self._entry = widgets.entry(self.canvas, self.ui, secret=self.field == "secret")
            # Enter in the field presses the main button; Esc cancels, as everywhere in the dialog.
            self._entry.bind("<Return>", lambda e: self.choose(len(self.buttons) - 1))
            self._entry.bind("<KP_Enter>", lambda e: self.choose(len(self.buttons) - 1))
            self._entry.bind("<Escape>", lambda e: self.close(self.cancel_value))
            self._entry.insert(0, self.value)
            # After a try that did not do, the field itself says so (its refused edge) until the next key typed.
            if self.field_error:
                self._entry.set_error(True)
            # Tab and Shift+Tab go round inside the dialog: the words, Show, the buttons.
            self._trap_field(self._entry)
        self._window = self.canvas.create_window(x, y, window=self._entry, anchor="nw", width=width, height=height,
                                                 tags=("card", "field"))

    def entry(self):
        """The dialog's text field (None without one)."""
        return self._entry

    def set_progress(self, fraction, status):
        """How far the work is (0 to 1, or None while not known) and the line under the track; on the window's
        thread."""
        self.fraction, self.status = fraction, status
        if self.closed or not self.canvas.winfo_exists():
            return
        items = self.canvas.find_withtag("status")
        if not items and status:
            # The first line under the track: the panel grows by a line, so it is drawn again.
            self._draw()
            return
        for item in items:
            self.canvas.itemconfigure(item, text=status or " ")
        self._fill()

    def _fill(self):
        """The share done as a lit bar along the track (the sweeping light while it is not known)."""
        c = self.canvas
        tracks = c.find_withtag("track")
        if not tracks or self.fraction is None:
            return
        left, top, right, bottom = c.coords(tracks[0])
        for item in c.find_withtag("fill"):
            c.delete(item)
        end = left + (right - left) * max(0.0, min(1.0, self.fraction))
        c.create_rectangle(left, top, end, bottom, fill=self.style["accent"], width=0, tags=("card", "fill"))
        # The busy stripes stand down once the share is known.
        c.itemconfigure("busy", state="hidden")

    def _track(self, track):
        """The progress track: while the share done is not known, the whole track in the dialog's colour with the
        game's moving stripes over it, as a busy key has them: work going on, never a part done (a light
        sweeping part of the track read as a bar a third full)."""
        c = self.canvas
        left, top, right, bottom = track
        c.create_rectangle(left, top, right, bottom, fill=theme.RAIL, width=0, tags=("card", "track"))
        width, height = max(1, int(right - left)), max(1, int(bottom - top))
        accent, rail = art._rgb(self.style["accent"]), art._rgb(theme.RAIL)
        # The track a step towards the dialog's colour, the stripes light over it.
        base = Image.new("RGB", (width, height), tuple(int(r + (a - r) * 0.55) for a, r in zip(accent, rail)))
        self._busy_pictures = []
        for i in range(8):
            stripes = art.busy_stripes(width, height, i / 8.0, self.ui.scale)
            frame = base.copy()
            frame.paste(Image.new("RGB", (width, height), (255, 255, 255)), (0, 0), stripes.getchannel("A"))
            self._busy_pictures.append(ImageTk.PhotoImage(frame, master=c))
        self._busy_frame = 0
        c.create_image(left, top, image=self._busy_pictures[0], anchor="nw", tags=("card", "busy"))
        self._sweep(self.generation)

    def _sweep(self, generation):
        """Move the stripes one step (they run only while work is going on, and stop with the dialog)."""
        if self.closed or generation != self.generation or not self.canvas.winfo_exists():
            return
        if self.fraction is not None:
            # The share done is drawn instead (_fill); the stripes wait, in case it is not known again.
            self._fill()
            self._later(100, self._sweep, generation)
            return
        self.canvas.itemconfigure("busy", state="normal")
        self._busy_frame = (self._busy_frame + 1) % len(self._busy_pictures)
        self.canvas.itemconfigure("busy", image=self._busy_pictures[self._busy_frame])
        self._later(60, self._sweep, generation)

    def _rise(self, generation, frame, offset):
        """Ease the panel up into place, quickly at first and slowing at the end."""
        if self.closed or generation != self.generation or not self.canvas.winfo_exists():
            return
        frame += 1
        t = frame / float(FRAMES)
        left = int(round(self.ui.px(RISE) * (1 - t) ** 3))
        self.canvas.move("card", 0, left - offset)
        if frame < FRAMES:
            self._later(16, self._rise, generation, frame, left)

    def _paint(self, i):
        look = "pressed" if self.pressed == i else ("hover" if self.hover == i else "normal")
        self.canvas.itemconfigure(self._items[i], image=self._images[i][(look, self.focus == i and self.ring)])

    # ------------------------------------------------------------------------------------------- input

    def _bind(self):
        c = self.canvas
        # Work under way (a progress dialog) cannot be cancelled from the keyboard.
        c.bind("<Escape>", lambda e: self.escape())
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            c.bind(key, lambda e: self.choose(self.focus))
        for key, step in (("<Right>", 1), ("<Left>", -1)):
            c.bind(key, lambda e, s=step: self.move(s))
        for key, step in (("<Tab>", 1), ("<Shift-Tab>", -1), ("<ISO_Left_Tab>", -1)):
            c.bind(key, lambda e, s=step: self.tab(s))
        # The ring shows where the keyboard is: off the buttons while it is in the dialog's field or on the window's own
        # keys (one keyboard mark on the screen, never two).
        # Tk tells the canvas of focus that goes to its field too (a FocusIn "on the way" to a child): the ring follows
        # where the keyboard really is, never the event alone (two rings, field and Save).
        c.bind("<FocusIn>", lambda e: self._ring_follows_focus(), add="+")
        c.bind("<FocusOut>", lambda e: self._ring_follows_focus(), add="+")
        # The page underneath must not scroll while the dialog is up.
        for wheel in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            c.bind(wheel, lambda e: "break")
        c.bind("<Configure>", self._resized)
        c.bind("<Destroy>", self._destroyed)

    def _take_input(self):
        """Keyboard and mouse go to the dialog only, once it is on screen."""
        if self.closed or not self.canvas.winfo_exists():
            return
        if not self.canvas.winfo_viewable():
            self._later(20, self._take_input)
            return
        if self.area is self.root:
            # Over the launcher's page: nothing under the dialog takes the pointer. A window of its own has only its
            # dialog and its header, whose keys must stay usable.
            try:
                self.canvas.grab_set()
            except tk.TclError:
                # Another program holds the grab for a moment; try again shortly.
                self._later(50, self._take_input)
        if self._entry is not None and self._entry.winfo_exists():
            # A dialog that asks for words takes them at once.
            self._entry.focus_set()
            self._show_ring(False)
        else:
            self.canvas.focus_set()

    def _later(self, ms, fn, *args):
        """A timer on the dialog's canvas, remembered so closing the dialog cancels it."""
        job = self.canvas.after(ms, lambda: (self._jobs.discard(job), fn(*args)))
        self._jobs.add(job)
        return job

    def _cancel_jobs(self):
        for job in list(self._jobs):
            try:
                self.canvas.after_cancel(job)
            except tk.TclError:
                pass
        self._jobs.clear()

    def tab_words(self):
        """The tab's name: English capitals in both languages, as a card's name, one word set for every
        window."""
        from opendmt3.client import i18n
        return i18n.english_of(self.title).upper()

    def tab(self, step):
        """Tab: the next button, or the previous one; past the last (or before the first), the window's own keys when
        it has them (minimize and close in its header), from which Tab comes back (window_root), or the dialog's field
        (its words, a password's Show key): round and round inside the dialog."""
        count = len(self.buttons)
        at_end = count and ((step > 0 and self.focus == count - 1) or (step < 0 and self.focus == 0))
        if at_end and self.keys:
            (self.keys[0] if step > 0 else self.keys[-1]).focus_set()
            return "break"
        if at_end and self._field_stops:
            (self._field_stops[0] if step > 0 else self._field_stops[-1]).focus_set()
            return "break"
        return self.move(step)

    def escape(self):
        """Esc: the dialog answered with its cancel value; a dialog of work under way with no button to stop it stays.
        The same from the dialog's buttons, its field and the window's own keys."""
        if self.progress and not self.buttons:
            return "break"
        self.close(self.cancel_value)
        return "break"

    def _trap_field(self, field):
        """Tab from the dialog's field goes on inside the dialog: from its words to a password's Show key, then to the
        buttons, and Shift+Tab back; the buttons' Tab comes round to the field (tab). Tk's own order would go on to the
        page under the dialog, whose keys the dialog's grab does not hold."""
        stops = [field.entry if hasattr(field, "entry") and not callable(field.entry) else field]
        if getattr(field, "toggle", None) is not None:
            stops.append(field.toggle)
        self._field_stops = stops
        for i, stop in enumerate(stops):
            stop.bind("<Tab>", lambda e, i=i: self._from_field(i, 1))
            for back in ("<Shift-Tab>", "<ISO_Left_Tab>"):
                stop.bind(back, lambda e, i=i: self._from_field(i, -1))

    def _from_field(self, i, step):
        """Tab from the field's `i`th stop: its next stop, or past its last the buttons (the first; Shift+Tab before
        its first, the last)."""
        j = i + step
        if 0 <= j < len(self._field_stops):
            self._field_stops[j].focus_set()
        else:
            self.come_back(last=step < 0)
        return "break"

    def come_back(self, last):
        """The keyboard back from the window's keys: on the first button, or on the last (Shift+Tab)."""
        if self.buttons:
            old, self.focus = self.focus, (len(self.buttons) - 1 if last else 0)
            self._paint(old)
        self.canvas.focus_set()

    def _ring_follows_focus(self):
        """The ring on the buttons only while the keyboard is on the dialog's canvas itself."""
        try:
            on = self.canvas.winfo_exists() and self.canvas.focus_get() is self.canvas
        except (KeyError, tk.TclError):
            # The keyboard in a window Tk does not name, or none.
            on = False
        self._show_ring(on)

    def _show_ring(self, on):
        if self.closed or on == self.ring:
            return
        self.ring = on
        if self.buttons and getattr(self, "_items", None):
            self._paint(self.focus)

    def move(self, step):
        """Move the ring to the next or the previous button."""
        if self.buttons:
            old, self.focus = self.focus, (self.focus + step) % len(self.buttons)
            self._paint(old)
            self._paint(self.focus)
        return "break"

    def _enter(self, i, event):
        self.hover = i
        self.canvas.configure(cursor="hand2")
        self._paint(i)

    def _leave(self, i, event):
        self.hover = None
        self.canvas.configure(cursor="")
        self._paint(i)

    def _press(self, i, event):
        self.pressed = i
        self._paint(i)

    def _release(self, i, event):
        """A click counts when it ends over the same button (drag off to change your mind)."""
        self.pressed = None
        x, y = self.canvas.canvasx(event.x) - self.origin[0], self.canvas.canvasy(event.y) - self.origin[1]
        left, top, right, bottom = self._boxes[i]
        if left <= x < right and top <= y < bottom:
            self.choose(i)
        elif not self.closed:
            self._paint(i)

    def choose(self, i):
        if 0 <= i < len(self.buttons):
            if self._entry is not None and self._entry.winfo_exists():
                # What was typed, for the caller (a password): taken before the field goes with the dialog.
                self.value = self._entry.get()
            self.close(self.buttons[i][1])
        return "break"

    # ----------------------------------------------------------------------------------------- closing

    def close(self, value):
        if self.closed:
            return
        self.closed, self.result = True, value
        self._cancel_jobs()
        try:
            self.canvas.grab_release()
            # The page under it, seen again whole.
            still_of(self.root).change(self.canvas.destroy)
        except tk.TclError:
            pass
        try:
            self.done.set(True)
            if self._before is not None and self._before.winfo_exists():
                self._before.focus_set()
        except tk.TclError:
            # The window itself is going.
            pass
        if self.on_close:
            self.on_close(value)

    def _destroyed(self, event):
        """The window was rebuilt or closed under the dialog: that answers as a cancel."""
        if event.widget is self.canvas and not self.closed:
            self.closed = True
            self._cancel_jobs()
            try:
                self.done.set(True)
            except tk.TclError:
                pass

    def _resized(self, event):
        # Before the first drawing (self.size unset) the size is about to be drawn anyway.
        if self.closed or self.size is None or (event.width, event.height) == self.size:
            return
        if self._resize_job is not None:
            self.canvas.after_cancel(self._resize_job)
        # Drawn again once the size settles (a drag sends many sizes).
        self._resize_job = self._later(80, self._redraw)

    def _redraw(self):
        self._resize_job = None
        if not self.closed and self.canvas.winfo_exists():
            self._draw()

    def set_words(self, message=None, detail=None):
        """Say something else in the open dialog (a folder chosen with its link, a password that did not open the
        archive): it is drawn again for the new words."""
        if message is not None:
            self.message = message
        if detail is not None:
            self.detail = detail
        if not self.closed and self.canvas.winfo_exists():
            self._draw()

    def wait(self):
        """Wait (the window keeps working) until the dialog is answered; returns the answer."""
        if not self.closed:
            try:
                self.root.wait_variable(self.done)
            except tk.TclError:
                pass
        return self.result

    # ------------------------------------------------------------------------------------------ checks

    def layout_problems(self):
        """Text or buttons outside the panel, text over the buttons, the panel outside the window: for the UI
        tests, which measure the dialog like the pages."""
        c, problems = self.canvas, []
        x0, y0 = self.origin
        panel = (x0, y0, x0 + self.panel_size[0], y0 + self.panel_size[1])
        width, height = self.size
        if panel[0] < 0 or panel[1] < 0 or panel[2] > width or panel[3] > height:
            problems.append("dialog: the panel does not fit the window (%r in %dx%d)" % (panel, width, height))
        tops = [y0 + b[1] for b in self._boxes]
        for item in c.find_withtag("words"):
            box = c.bbox(item)
            text = c.itemcget(item, "text")[:40]
            if box[0] < panel[0] or box[2] > panel[2] or box[1] < panel[1] or box[3] > panel[3]:
                problems.append("dialog: text outside the panel: %r" % text)
            if "button" not in " ".join(c.gettags(item)) and tops and box[3] > min(tops):
                problems.append("dialog: text runs into the buttons: %r" % text)
        tab_words = self.tab_words()
        if self.ui.fonts.tab_font(tab_words).measure(tab_words) > self._tab_room:
            problems.append("dialog: the title does not fit its tab: %r" % tab_words)
        for i, (left, top, right, bottom) in enumerate(self._boxes):
            words = self.buttons[i][0]
            # Between the two slopes, less a little air on each side.
            lean = int((bottom - top) * art.LEAN)
            if self.ui.fonts.dialog_button.measure(words) > right - left - 2 * (lean + self.ui.px(6)):
                problems.append("dialog: button words do not fit: %r" % words)
        return problems


def _buttons(words, kind, confirm, cancel):
    return [(cancel or words("common.cancel"), False, "neutral"), (confirm, True, KINDS[kind]["button"])]


def ask(app, kind, title, message, detail, confirm, cancel=None):
    """Ask before doing something; True when the player chose `confirm`. A question that changes or removes something
    (amber: "warn", "danger") starts on Cancel, so Enter alone never does it; other questions start on their main
    button."""
    dialog = Dialog(app.root, app.ui, kind, title, message, detail, _buttons(app.words, kind, confirm, cancel),
                    default=0 if kind in ("danger", "warn") else 1, cancel=False)
    app.dialog = dialog
    try:
        return bool(dialog.wait())
    finally:
        app.dialog = None


def choose(app, kind, title, message, detail, answers):
    """Ask a question with more than one way on: `answers` are [(words, value, look)] after Cancel. Returns the value
    chosen, or None for Cancel. It starts on Cancel, so Enter alone does nothing (as the OpenDMTQ PC client's)."""
    buttons = [(app.words("common.cancel"), None, "neutral")] + list(answers)
    dialog = Dialog(app.root, app.ui, kind, title, message, detail, buttons, default=0, cancel=None)
    app.dialog = dialog
    try:
        return dialog.wait()
    finally:
        app.dialog = None


def tell(app, kind, title, message, detail=None, ok=None):
    """Tell the player something that needs reading before going on (one button)."""
    dialog = Dialog(app.root, app.ui, kind, title, message, detail,
                    [(ok or app.words("common.ok"), True, KINDS[kind]["button"])], default=0, cancel=True)
    app.dialog = dialog
    try:
        dialog.wait()
    finally:
        app.dialog = None


def window_root(title="openDMT3", language="en", label="LAUNCHER"):
    """A window of its own for dialogs, when there is no launcher window to draw over: (root, ui).

    It wears the product's own header, not the system's caption: openDMT3's lockup with `label` at DMT3's foot (SETUP
    for the installer, LAUNCHER for the launcher's own windows; no version, which a DMT3 this small has no room over,
    and which the installer's question says) and a minimize and a close key drawn as the product's keys, which Tab
    reaches past the dialog's buttons; the window is dragged by the header, and a pixel of edge keeps it off the
    desktop. On Windows the system's caption and frame are taken away (frameless) while the taskbar button,
    Alt+Tab, the system menu and minimizing from the taskbar stay; elsewhere the system's frame stays over it. The
    window's title stays set for the taskbar (and for the tests that find the window by it)."""
    safety.refuse_windows_in_tests("a dialog window")
    from opendmt3.client import i18n, widgets
    theme.register_fonts()
    root = tk.Tk()
    root.title(title)
    # The edge: the window's own colour shows a pixel round its inside.
    root.configure(bg=theme.SLOT_EDGE)
    set_icon(root)
    scale = theme.scale_of(root)
    ui = widgets.Ui(root, theme.Fonts(root, language), scale, i18n.Words(language))
    px = ui.px
    inside = tk.Frame(root, bg=theme.BG)
    inside.place(x=1, y=1, relwidth=1, relheight=1, width=-2, height=-2)
    head = tk.Frame(inside, bg=theme.BAR, height=px(HEAD))
    head.pack(side="top", fill="x")
    head.pack_propagate(False)
    # The header's seam, as the menu column's along the page.
    tk.Frame(inside, bg=theme.LINE, height=1).pack(side="top", fill="x")
    body = tk.Frame(inside, bg=theme.BG)
    body.pack(side="top", fill="both", expand=True)
    lockup = art.brand(scale, "", label=label, width=HEAD_MARK)
    image = ImageTk.PhotoImage(lockup, master=head)
    mark = tk.Label(head, image=image, bg=theme.BAR, bd=0, padx=0, pady=0)
    # Kept on the label: Tk shows a picture only while Python holds it.
    mark.image, mark.opendmt3_picture = image, lockup
    mark.pack(side="left", padx=(px(16), 0))
    close = widgets.Button(head, ui, "\u00d7", lambda: close_window(root), size="small")
    close.pack(side="right", padx=(px(8), px(12)))
    minimize = widgets.Button(head, ui, "\u2212", root.iconify, size="small")
    minimize.pack(side="right")
    keys = [minimize, close]
    for i, key in enumerate(keys):
        # Tab goes on to the next key, and past the last back to the dialog's first button (Shift+Tab the other way).
        key.bind("<Tab>", lambda e, i=i: _tab_from_key(root, keys, i, 1))
        for back in ("<Shift-Tab>", "<ISO_Left_Tab>"):
            key.bind(back, lambda e, i=i: _tab_from_key(root, keys, i, -1))
        # Esc does what it does elsewhere in the window: the dialog's.
        key.bind("<Escape>", lambda e: _escape_from_key(root))
    for grip in (head, mark):
        grip.bind("<ButtonPress-1>", lambda e: _drag(root))
    root.opendmt3_body, root.opendmt3_keys, root.opendmt3_head = body, keys, head
    # The room the header, its seam and the edge take over the dialog's own.
    root.opendmt3_chrome = px(HEAD) + 1 + 2
    width, height = px(WIDTH) + 2 * px(MARGIN) + px(40) + 2, px(400) + root.opendmt3_chrome
    x, y = _centre(root, width, height)
    root.geometry("%dx%d+%d+%d" % (width, height, x, y))
    root.resizable(False, False)
    # Seen once its first dialog is drawn (Dialog lifts it), and in any case soon.
    root.opendmt3_curtain = Curtain(root)
    root.after(1500, root.opendmt3_curtain.lift)
    # Shown once before a dialog is drawn, so the window has its real size to draw for.
    root.update()
    root.opendmt3_frameless = frameless(root)
    if root.opendmt3_frameless:
        set_size(root, width, height)
    # The person just started it: it takes the keyboard, so Enter and Esc answer it at once.
    root.focus_force()
    return root, ui


def close_window(root):
    """The header's close key: what closing the window from the system does (its WM_DELETE_WINDOW handler: the
    installer waits while files are being written, PLAY goes on), or the window goes."""
    handler = root.protocol("WM_DELETE_WINDOW")
    if handler:
        root.tk.call(handler)
    else:
        root.destroy()


def _tab_from_key(root, keys, i, step):
    """Tab from one of the header's keys: the next key, or back to the dialog's buttons past the ends."""
    j = i + step
    if 0 <= j < len(keys):
        keys[j].focus_set()
    else:
        dialog = getattr(root, "opendmt3_dialog", None)
        if dialog is not None and not dialog.closed:
            dialog.come_back(last=step < 0)
    return "break"


def _escape_from_key(root):
    """Esc on the header's keys: the dialog's own Esc (its cancel value, or nothing while work it cannot stop runs)."""
    dialog = getattr(root, "opendmt3_dialog", None)
    if dialog is not None and not dialog.closed:
        return dialog.escape()
    return "break"


def _drag(root):
    """A press on the header moves the window as a press on a caption does (Windows: the system's own move)."""
    if not getattr(root, "opendmt3_frameless", False):
        return
    try:
        import ctypes
        hwnd = int(root.wm_frame(), 16)
        ctypes.windll.user32.ReleaseCapture()
        # WM_NCLBUTTONDOWN on HTCAPTION: as if the caption had been pressed. Posted, for the window's own loop to take:
        # Windows moves the window within that message until the button is up, and whatever of Python's ran meanwhile (a
        # progress bar's timer, a binding) within a call of Python's own into Windows ended the program.
        ctypes.windll.user32.PostMessageW(hwnd, 0x00A1, 2, 0)
    except Exception:  # noqa: BLE001  (the window stays where it is)
        log.exception("could not move the window")


def frameless(root):
    """On Windows, the window's caption and frame taken away (its header is the product's: window_root), keeping what
    the frame gave: the taskbar button with the icon and the title, Alt+Tab, the system menu (Alt+Space), minimizing
    and restoring from the taskbar; Windows 11's rounded corners where it offers them. True when done; elsewhere the
    system's frame stays (False)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = int(root.wm_frame(), 16)
        gwl_style, gwl_exstyle = -16, -20
        ws_caption, ws_thickframe, ws_minimizebox, ws_sysmenu = 0x00C00000, 0x00040000, 0x00020000, 0x00080000
        ws_ex_appwindow = 0x00040000
        style = user32.GetWindowLongW(hwnd, gwl_style)
        style = (style & ~(ws_caption | ws_thickframe)) | ws_minimizebox | ws_sysmenu
        user32.SetWindowLongW(hwnd, gwl_style, ctypes.c_int32(style & 0xFFFFFFFF).value)
        extended = user32.GetWindowLongW(hwnd, gwl_exstyle) | ws_ex_appwindow
        user32.SetWindowLongW(hwnd, gwl_exstyle, ctypes.c_int32(extended & 0xFFFFFFFF).value)
        # The frame drawn again for the new style, in place: SWP_NOSIZE, NOMOVE, NOZORDER, NOACTIVATE, FRAMECHANGED.
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    except Exception:  # noqa: BLE001  (the system's frame stays: the window still works)
        log.exception("could not take the window's frame away")
        return False
    try:
        # DWMWA_WINDOW_CORNER_PREFERENCE (33) = DWMWCP_ROUND (2): Windows 11 rounds the window's corners.
        preference = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(preference), ctypes.sizeof(preference))
    except Exception:  # noqa: BLE001  (an older Windows: square corners)
        pass
    return True


def set_size(root, width, height):
    """The window's inside `width` x `height`. Tk still counts the caption and frame a frameless window had (they were
    taken away behind its back) and makes its inside larger by them: what it adds is asked away again until the
    inside is the size asked."""
    asked_w, asked_h = width, height
    root.geometry("%dx%d" % (asked_w, asked_h))
    if not getattr(root, "opendmt3_frameless", False):
        return
    for _ in range(4):
        root.update_idletasks()
        extra_w, extra_h = root.winfo_width() - width, root.winfo_height() - height
        if not extra_w and not extra_h:
            return
        asked_w, asked_h = asked_w - extra_w, asked_h - extra_h
        root.geometry("%dx%d" % (asked_w, asked_h))


def _centre(root, width, height):
    """Where a window of `width` x `height` goes: across the middle of the work area of the monitor under the
    pointer (Windows; the taskbar left out), a third of the way down, else of the whole screen."""
    x0, y0, w, h = 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class MonitorInfo(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                            ("dwFlags", wintypes.DWORD)]

            point = wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
            # MONITOR_DEFAULTTONEAREST: the monitor nearest the pointer.
            monitor = ctypes.windll.user32.MonitorFromPoint(point, 2)
            info = MonitorInfo()
            info.cbSize = ctypes.sizeof(MonitorInfo)
            if ctypes.windll.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                work = info.rcWork
                x0, y0, w, h = work.left, work.top, work.right - work.left, work.bottom - work.top
        except Exception:  # noqa: BLE001  (the whole screen, as before)
            pass
    return x0 + (w - width) // 2, y0 + max(0, (h - height) // 3)


def fit(root, ui, dialog):
    """Make a window of its own as tall as its dialog's panel, with the same room above and below (and its header)."""
    px = ui.px
    height = dialog.panel_size[1] + 2 * px(MARGIN) + px(16) + getattr(root, "opendmt3_chrome", 0)
    if height != root.winfo_height():
        set_size(root, root.winfo_width(), height)


def set_icon(root):
    """The window's own icon (the mark) instead of Tk's feather, in the title bar and on the taskbar."""
    try:
        root.opendmt3_icon = ImageTk.PhotoImage(art.mark(64), master=root)
        root.iconphoto(True, root.opendmt3_icon)
    except tk.TclError:
        pass


def window(kind, title, message, detail=None, buttons=(), default=0, cancel=None, language="en", label="LAUNCHER"):
    """A dialog in a window of its own, over the title screen's shards, for when the launcher cannot open its
    window (`label`: the header's role word, SETUP for the installer's). Returns (root, dialog); the window closes
    itself once the dialog is answered."""
    root, ui = window_root(language=language, label=label)
    dialog = Dialog(root, ui, kind, title, message, detail, buttons, default=default, cancel=cancel,
                    window=lambda w, h: art.shards(w, h, seed=29), on_close=lambda value: root.destroy())
    fit(root, ui, dialog)
    root.protocol("WM_DELETE_WINDOW", lambda: dialog.close(cancel))
    return root, dialog


def standalone(kind, title, message, detail=None, buttons=(), default=0, cancel=None, language="en", label="LAUNCHER"):
    """window() and wait for the answer: the chosen button's value (`cancel` when the window is closed)."""
    root, dialog = window(kind, title, message, detail, buttons, default, cancel, language, label)
    root.mainloop()
    return dialog.result


class PathDialog(Dialog):
    """A dialog with one path to type above its buttons (where a file is saved): the launcher's own Save dialog, in
    the shape of every other one, instead of Windows' file box. The path starts as given and is chosen whole when the
    dialog opens, so typing replaces it; Enter in it presses the main button, Esc cancels, Tab goes to the buttons."""

    # The gap from the path's slot to the buttons (logical pixels): the base dialog's, as under the archive password's
    # slot.
    UNDER = 28

    def __init__(self, root, ui, kind, title, message, detail, label, path, buttons, **kwargs):
        self.label, self.path = label, path
        # The box, made with the first drawing and kept across the ones after (a resize draws everything again).
        self.entry = None
        # What was typed, read before the box goes with the dialog.
        self.typed = path
        super().__init__(root, ui, kind, title, message, detail, buttons, **kwargs)

    def _layout(self, width, height):
        """The base dialog's layout with the path's label and box where the buttons were, and the buttons under it."""
        lay = super()._layout(width, height)
        from opendmt3.client import widgets
        px, c, fonts = self.ui.px, self.canvas, self.ui.fonts
        panel_w, panel_h = lay["panel"]
        top = lay["buttons"][0][1]
        # A stacked field: its name in the forms' small semibold ash, 6 px over a page's slot (34 px), and the
        # dialog's gap under it to the buttons.
        name_h = fonts.label.metrics("linespace")
        box = px(widgets.Field.HEIGHTS["md"])
        room = name_h + px(widgets.Form.NAME_GAP) + box + px(self.UNDER)
        lay["buttons"] = [(x, y + room, w) for x, y, w in lay["buttons"]]
        lay["panel"] = (panel_w, panel_h + room)
        if self.entry is None:
            # In the launcher's own field look (widgets.entry), inside the dialog's canvas, so the dialog's grab takes it.
            self.entry = widgets.entry(c, self.ui, width=1)
            self.entry.insert(0, self.path)
            # Enter saves, Esc cancels, Tab goes to the buttons, as everywhere in the dialog.
            self.entry.bind("<Return>", lambda e: self.choose(len(self.buttons) - 1))
            self.entry.bind("<KP_Enter>", lambda e: self.choose(len(self.buttons) - 1))
            self.entry.bind("<Escape>", lambda e: self.close(self.cancel_value))
            # Tab to the buttons and Shift+Tab to the last one; the buttons' Tab comes round to the path.
            self._trap_field(self.entry)
        c.create_text(px(PAD), top, text=self.label, font=fonts.label, fill=theme.MUTED, anchor="nw",
                      tags=("card", "words"))
        # The box spans the text's width; its window moves with the card as the dialog rises.
        c.create_window(px(PAD), top + name_h + px(widgets.Form.NAME_GAP), window=self.entry, anchor="nw",
                        width=panel_w - 2 * px(PAD), height=box, tags=("card", "field"))
        return lay

    def _take_input(self):
        """The dialog's own grab, then the typing goes to the path, chosen whole."""
        super()._take_input()
        if not self.closed and self.entry is not None and self.canvas.winfo_viewable():
            self.entry.focus_set()
            self._show_ring(False)
            self.entry.select_range(0, "end")
            self.entry.icursor("end")

    def close(self, value):
        if not self.closed and self.entry is not None:
            try:
                # The box goes with the canvas: what it holds is read first.
                self.typed = self.entry.get()
            except tk.TclError:
                pass
        super().close(value)


class CodeDialog(Dialog):
    """The launcher's code way: the user code as the dialog's words, where to open it under them, and the address's QR
    code (dark on white, as a phone reads one) where a field would be, above Cancel. The sign-in's own thread closes it
    once the person answers on their device."""

    # The QR code's side (logical pixels) and its quiet zone (modules).
    SIDE, QUIET = 168, 3

    def __init__(self, root, ui, title, code, detail, address, buttons, **kwargs):
        from opendmt3.server.services import qr
        self.grid = qr.encode(address)
        super().__init__(root, ui, "info", title, code, detail, buttons, **kwargs)

    def _layout(self, width, height):
        lay = super()._layout(width, height)
        px, c = self.ui.px, self.canvas
        panel_w, panel_h = lay["panel"]
        top = lay["buttons"][0][1]
        side = px(self.SIDE)
        room = side + px(28)
        lay["buttons"] = [(x, y + room, w) for x, y, w in lay["buttons"]]
        lay["panel"] = (panel_w, panel_h + room)
        # The code on its own white square, the modules as squares of one size.
        count = len(self.grid) + 2 * self.QUIET
        module = side / count
        left = (panel_w - side) // 2
        c.create_rectangle(left, top, left + side, top + side, fill="#ffffff", outline="", tags=("card", "qr"))
        for r, row in enumerate(self.grid):
            for col, dark in enumerate(row):
                if dark:
                    x, y = left + (col + self.QUIET) * module, top + (r + self.QUIET) * module
                    c.create_rectangle(x, y, x + module, y + module, fill="#000000", outline="",
                                       tags=("card", "qr"))
        return lay

    def _draw(self, rise=False):
        super()._draw(rise)
        # The code's squares are drawn with the layout, before the panel's picture, which lies over them: raised.
        self.canvas.tag_raise("qr")


def ask_path(app, kind, title, message, detail, label, path, confirm):
    """Ask for a path to save to, in the launcher's own dialog (PathDialog); the path typed (stripped) when the player
    chose `confirm`, None for Cancel. It starts on the main button, as a question that removes nothing does."""
    dialog = PathDialog(app.root, app.ui, kind, title, message, detail, label, path,
                        _buttons(app.words, kind, confirm, None), default=1, cancel=False)
    app.dialog = dialog
    try:
        return dialog.typed.strip() if dialog.wait() else None
    finally:
        app.dialog = None
