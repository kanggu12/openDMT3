"""The window while what is in it is made again: what was on it stays, and the new picture comes in its place whole.

Every widget of a page is a window of its own to Windows, drawn by itself as it is made, laid out and taken away, so a
card made again for one choice showed up to sixty half-made pictures over half a second. Here the window's picture is
laid over it (Veil) while that happens, and once the new widgets have their places and are drawn the picture lets them
through: a short fade, or at once where Windows is set to show no animations. Where no picture can be laid over it (Wine
draws nothing under another window), Windows is told to draw nothing in it meanwhile (Hold), and all of it once at the
end. A window of its own is not seen before it is drawn at all (Curtain).

On another system than Windows (the tests' virtual screens) both do nothing but run what they are given."""
import logging
import sys
import tkinter as tk
from time import monotonic

from opendmt3.client.timers import cancel, later

log = logging.getLogger("opendmt3.launcher")

# The fade's steps and the time between them (milliseconds): a tenth of a second, over before it is in the way.
FADE, STEP = 8, 12
# The turns of the window a new layout is given to settle, at most (each ends when nothing waits to be done), and the
# longest it stays behind the old picture after it was made (milliseconds): a layout that never settled would never show.
TURNS, LONGEST = 12, 1500
# How long a new page waits for what is read for it on a thread, behind the old one (milliseconds): most come within it and
# show with their page; a page that said "Reading" first and had it a moment later was two changes for one.
WAIT = 400
# The turns it takes a new widget to be drawn: told to, its own drawing, the pictures in it.
DRAWN = 4


def turn(widget, func):
    """Run func() once the window has seen to what is waiting: what Windows told it, and the drawing that came of it. A
    timer first, as an idle moment alone is no turn: one update_idletasks(), wherever in the launcher, runs every idle
    function there is, those they add with them, and no window's own drawing in between."""
    later(widget, lambda: later(widget, func), 0)


def on_wine():
    """Whether this Windows is Wine, which has no desktop put together from the windows' pictures."""
    try:
        import ctypes
        return hasattr(ctypes.WinDLL("ntdll"), "wine_get_version")
    except (AttributeError, OSError):
        return False


def animations():
    """False when Windows is set to show no animations (Settings > Accessibility > Animation effects)."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        on = ctypes.c_int(1)
        # SPI_GETCLIENTAREAANIMATION
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
        return bool(on.value)
    except (AttributeError, OSError):
        return True


class Hold:
    """A window that draws nothing until drop(): the screen keeps what it has there, and then gets all of it at once, as
    fast as its widgets draw."""

    # Its end is the new picture itself: no fade, and nothing drawn before it.
    fades = False

    def __init__(self, top):
        import ctypes
        self.user, self.inside = ctypes.windll.user32, top.winfo_id()
        # WM_SETREDRAW. The whole window: a part alone would be painted over by what it stands on.
        self.user.SendMessageW(self.inside, 0x000B, 0, 0)

    def follow(self):
        """Nothing lies over the window: nothing to move."""

    def drop(self):
        if self.inside:
            self.user.SendMessageW(self.inside, 0x000B, 1, 0)
            # All of it drawn again, the widgets in it too: RDW_INVALIDATE | RDW_ALLCHILDREN.
            self.user.RedrawWindow(self.inside, None, None, 0x0001 | 0x0080)
        self.inside = None


class Veil:
    """A window's picture as it is now, laid over it: a window with nothing but that picture, right over the launcher's
    in the order of the desktop's windows (never over another program's), which the pointer and the keys go through."""

    fades = True

    def __init__(self, top):
        import ctypes
        from ctypes import wintypes as t
        self.ctypes, self.t = ctypes, t
        # Libraries of our own: the types set here are nobody else's.
        self.user, self.gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        user, gdi = self.user, self.gdi

        class Blend(ctypes.Structure):
            _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("share", ctypes.c_ubyte),
                        ("format", ctypes.c_ubyte)]

        self.Blend = Blend
        for function, result, taken in (
                (user.GetDCEx, t.HDC, (t.HWND, t.HANDLE, t.DWORD)),
                (user.ReleaseDC, ctypes.c_int, (t.HWND, t.HDC)),
                (user.ClientToScreen, t.BOOL, (t.HWND, ctypes.POINTER(t.POINT))),
                (user.GetWindow, t.HWND, (t.HWND, t.UINT)),
                (user.CreateWindowExW, t.HWND, (t.DWORD, t.LPCWSTR, t.LPCWSTR, t.DWORD) + (ctypes.c_int,) * 4
                 + (t.HWND, t.HANDLE, t.HANDLE, ctypes.c_void_p)),
                (user.DestroyWindow, t.BOOL, (t.HWND,)),
                (user.SetWindowPos, t.BOOL, (t.HWND, t.HWND) + (ctypes.c_int,) * 4 + (t.UINT,)),
                (user.UpdateLayeredWindow, t.BOOL, (t.HWND, t.HDC, ctypes.c_void_p, ctypes.c_void_p, t.HDC,
                                                    ctypes.c_void_p, t.DWORD, ctypes.c_void_p, t.DWORD)),
                (gdi.CreateCompatibleDC, t.HDC, (t.HDC,)),
                (gdi.CreateCompatibleBitmap, t.HANDLE, (t.HDC, ctypes.c_int, ctypes.c_int)),
                (gdi.SelectObject, t.HANDLE, (t.HDC, t.HANDLE)),
                (gdi.BitBlt, t.BOOL, (t.HDC,) + (ctypes.c_int,) * 4 + (t.HDC, ctypes.c_int, ctypes.c_int, t.DWORD)),
                (gdi.DeleteObject, t.BOOL, (t.HANDLE,)),
                (gdi.DeleteDC, t.BOOL, (t.HDC,))):
            function.restype, function.argtypes = result, taken
        self.inside = top.winfo_id()
        self.hwnd, self.memory, self.bitmap = None, None, None
        width, height = top.winfo_width(), top.winfo_height()
        if on_wine():
            raise OSError("Wine draws nothing under another window")
        # The window's own drawing, its children's with it (DCX_CACHE leaves them in).
        source = user.GetDCEx(self.inside, None, 0x2)
        if not source:
            raise OSError("no drawing of the window")
        try:
            self.memory = gdi.CreateCompatibleDC(source)
            self.bitmap = gdi.CreateCompatibleBitmap(source, width, height)
            self._was = gdi.SelectObject(self.memory, self.bitmap)
            # SRCCOPY.
            copied = gdi.BitBlt(self.memory, 0, 0, width, height, source, 0, 0, 0x00CC0020)
        finally:
            user.ReleaseDC(self.inside, source)
        frame = int(top.wm_frame(), 16)
        if copied:
            # WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW; WS_POPUP; the launcher's window
            # its owner: it goes with it.
            self.hwnd = user.CreateWindowExW(0x00080000 | 0x20 | 0x08000000 | 0x80, "Static", None, 0x80000000, 0, 0,
                                             width, height, frame, None, None, None)
        if not self.hwnd:
            self.drop()
            raise OSError("no window for the picture")
        size, start, at = t.SIZE(width, height), t.POINT(0, 0), self._place()
        blend = Blend(0, 0, 255, 0)
        # ULW_ALPHA.
        if not user.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(at), ctypes.byref(size), self.memory,
                                        ctypes.byref(start), 0, ctypes.byref(blend), 2):
            self.drop()
            raise OSError("the picture was not taken")
        # Right over the launcher's window: after the one that stands before it (GW_HWNDPREV), or first. SWP_NOSIZE |
        # SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW.
        before = user.GetWindow(frame, 3)
        user.SetWindowPos(self.hwnd, before if before != self.hwnd else None, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
        # On the screen before anything changes under it: Windows puts the desktop together at each refresh, and one that
        # had the change but not yet the picture over it would show the new, the old and the new again.
        try:
            ctypes.WinDLL("dwmapi").DwmFlush()
        except (AttributeError, OSError):
            pass

    def _place(self):
        at = self.t.POINT(0, 0)
        self.user.ClientToScreen(self.inside, self.ctypes.byref(at))
        return at

    def follow(self):
        """The launcher's window moved: the picture with it."""
        if self.hwnd:
            at = self._place()
            # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE.
            self.user.SetWindowPos(self.hwnd, None, at.x, at.y, 0, 0, 0x1 | 0x4 | 0x10)

    def show(self, share):
        """How much of the picture is left (1: all of it)."""
        blend = self.Blend(0, 0, max(0, min(255, int(round(255 * share)))), 0)
        self.user.UpdateLayeredWindow(self.hwnd, None, None, None, None, None, 0, self.ctypes.byref(blend), 2)

    def drop(self):
        """The picture away, and all that held it."""
        if self.hwnd:
            self.user.DestroyWindow(self.hwnd)
        if self.memory:
            if self.bitmap:
                self.gdi.SelectObject(self.memory, self._was)
                self.gdi.DeleteObject(self.bitmap)
            self.gdi.DeleteDC(self.memory)
        self.hwnd, self.memory, self.bitmap = None, None, None


class Still:
    """A window kept as it looks while what is in it is made again (still_of gives a window's own)."""

    # Why no picture is laid over the window is said once.
    told = False

    def __init__(self, top):
        self.top = top
        # What the layout comes to, the same over two turns once it has settled: each page area adds its own.
        self.heights = []
        # Being changed now; what is to be done once settled; the timer that ends what lasts too long; the old picture.
        self.held, self.when_settled, self.timer, self.veil = False, [], None, None
        # The old picture is on its way out, and since when it was there; how many changes there were (a new one calls off
        # the last one's uncovering).
        self.fading, self.since, self.changes = False, 0.0, 0
        # What the change under way still waits for (wait), and whether its layout has settled meanwhile.
        self.waits, self.settled = [], False
        # Behind a Curtain: nothing of it is seen, so there is no picture to keep.
        self.unseen, self.curtain = False, None
        # On the screen and drawn: a window back from the taskbar is there for a moment before anything in it is, and a
        # picture of that would be a blank one.
        self.drawn = bool(top.winfo_viewable())
        top.bind("<Configure>", lambda e: self.veil is not None and self.veil.follow(), add="+")
        top.bind("<Map>", lambda e: e.widget is top and self._mapped(DRAWN), add="+")
        top.bind("<Unmap>", lambda e: e.widget is top and self._unmapped(), add="+")

    def _mapped(self, turns):
        if turns and self.top.winfo_viewable():
            turn(self.top, lambda: self._mapped(turns - 1))
        else:
            self.drawn = bool(self.top.winfo_viewable())

    def _unmapped(self):
        self.drawn = False

    def change(self, make, settled=None):
        """Run make() with the window's picture kept; `settled()` once the new layout has its final height, before it
        shows. A change made inside another, or before the last one shows, shows together with it."""
        if self.held or not (self.top.winfo_viewable() and (self.drawn or self.unseen)):
            # Part of a change under way; or not on the screen, or only just: nothing of it is seen yet.
            made = make()
            if settled is not None:
                self.then(settled)
            # What the change under way still waited for may have gone with what was there.
            self._go_on()
            return made
        if self.veil is None or self.fading:
            # What changed before (the pressed control's own new look) is drawn first: a press answers at once.
            self.top.update_idletasks()
        self._cover()
        self.held = True
        self.changes += 1
        # From here on: what is made may keep the window to itself (a dialog that says an error).
        self.timer = later(self.top, self._show, LONGEST)
        try:
            return make()
        finally:
            if self.held:
                if settled is not None:
                    self.when_settled.append(settled)
                if self.top.winfo_exists():
                    self._settle(TURNS, None, 0)
            elif settled is not None and self.top.winfo_exists():
                # Shown meanwhile.
                self._run(settled)

    def wait(self, widget=None):
        """The change under way shows only once the function given back is called (WAIT at most, and no longer than
        `widget`, what it is read for, is there); with none under way there is nothing to wait for."""
        mark = object(), widget or self.top
        if self.held:
            self.waits.append(mark)
            later(self.top, lambda: came(), WAIT)

        def came():
            if mark in self.waits:
                self.waits.remove(mark)
                self._go_on()
        return came

    def _go_on(self):
        """The change under way looked at once more when nothing it waited for is left: what came, or what took the place
        of what waited, has changed the layout."""
        self.waits = [(mark, widget) for mark, widget in self.waits if widget.winfo_exists()]
        if self.held and self.settled and not self.waits:
            self.settled = False
            self._settle(TURNS, None, 0)

    def then(self, func):
        """Run func() once the window has its new layout: now, when nothing is being changed."""
        if self.held:
            self.when_settled.append(func)
        else:
            func()

    def _height(self):
        # The areas that went with an earlier page are left out for good.
        self.heights = [(area, height) for area, height in self.heights if area.winfo_exists()]
        return [height() for _, height in self.heights]

    def _settle(self, turns, before, same):
        """Once everything waiting is done, look whether the layout still moves, and show it when it does not."""
        def look():
            if not self.held:
                # Shown meanwhile (it took too long).
                return
            self.top.update_idletasks()
            now = self._height()
            calm = same + 1 if now == before else 0
            if calm >= 2 or turns <= 0:
                if self.waits:
                    self.settled = True
                else:
                    self._show()
            else:
                self._settle(turns - 1, now, calm)
        turn(self.top, look)

    def _run(self, settled):
        """One of the things to be done once settled: what goes wrong in it stays its own, as the window must show."""
        try:
            settled()
        except Exception:  # noqa: BLE001  (a page that went meanwhile has nothing left to settle)
            log.exception("the end of a change in the window failed")

    def _show(self):
        if not self.held:
            return
        cancel(self.top, self.timer)
        self.waits, self.settled = [], False
        try:
            # A change that one of these makes belongs to this one.
            while self.when_settled:
                self._run(self.when_settled.pop(0))
            self.top.update_idletasks()
        finally:
            # Whatever happens, no old picture stays over the window.
            self.held = False
            self._uncover(self.veil, DRAWN)

    def give_up(self):
        """The window as it is now, at once: something is about to be said over it, whatever was under way."""
        if self.curtain is not None:
            self.curtain.lift(0)
        if self.held:
            cancel(self.top, self.timer)
            self.held, self.waits, self.settled = False, [], False
        if self.veil is not None:
            self._away(self.veil)
        while self.when_settled:
            self._run(self.when_settled.pop(0))

    def _cover(self):
        """The window's picture over it. One still whole stays: what came under it since may not be drawn yet, and would be
        a half-made picture in the new one. One that fades goes first: it would be part of the new one; and one that has
        been there too long, or changes one after another would never be seen."""
        if self.veil is not None:
            if self.veil.fades and not self.fading and monotonic() - self.since < LONGEST / 1000.0:
                return
            self.veil.drop()
            self.veil = None
        self.fading, self.since = False, monotonic()
        if sys.platform != "win32" or self.unseen:
            return
        try:
            self.veil = Veil(self.top)
        except (OSError, ValueError, tk.TclError) as e:
            if not Still.told:
                Still.told = True
                log.info("the window is held while it is made again, with no picture over it: %s", e)
            self.veil = Hold(self.top)

    def _uncover(self, veil, turns):
        """The old picture away once the new one is drawn under it: a fade, or at once where animations are off."""
        if veil is None or veil is not self.veil or self.held:
            return
        if not veil.fades:
            self._away(veil)
        elif turns:
            # Called off by another change meanwhile (held again): that one uncovers it.
            change = self.changes
            turn(self.top, lambda: change == self.changes and self._uncover(veil, turns - 1))
        elif animations():
            self.fading = True
            self._fade(veil, 1)
        else:
            self._away(veil)

    def _fade(self, veil, step):
        if veil is not self.veil:
            # Another change took the window over.
            return
        if step >= FADE:
            self._away(veil)
            return
        # Quick at first, then slowing: the eye is on the new picture from the first step.
        veil.show((1 - step / float(FADE)) ** 2)
        later(self.top, lambda: self._fade(veil, step + 1), STEP)

    def _away(self, veil):
        veil.drop()
        if veil is self.veil:
            self.veil, self.fading = None, False


def still_of(widget):
    """The Still of the window `widget` is in."""
    top = widget.winfo_toplevel()
    made = getattr(top, "opendmt3_still", None)
    if made is None:
        made = top.opendmt3_still = Still(top)
    return made


class Curtain:
    """A window of its own not seen until it is drawn: Windows shows a new window at once, white or black or half made,
    and Tk draws what is in it one widget after another. Behind the curtain it has its place, its size and its drawing
    as any window; lift() shows it finished."""

    def __init__(self, top):
        self.top, self.down = top, False
        # Wine has no cloak, and a window once see-through keeps that style: its frame is then Wine's own, no longer the
        # window manager's.
        if sys.platform != "win32" or on_wine():
            return
        try:
            # Made see-through first: Windows' window exists only once it is shown, and the cloak is put on that.
            top.attributes("-alpha", 0.0)
            top.update_idletasks()
            self.down = self._cloak(True)
            still_of(top).unseen, still_of(top).curtain = self.down, self
            top.attributes("-alpha", 1.0)
        except tk.TclError:
            log.warning("a window could not be made unseen", exc_info=True)

    def _cloak(self, on):
        import ctypes
        value = ctypes.c_int(1 if on else 0)
        try:
            # DWMWA_CLOAK (13): laid out and drawn, shown to nobody (Windows 8 and later).
            return ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(self.top.wm_frame(), 16)), 13, ctypes.byref(value), ctypes.sizeof(value)) == 0
        except (AttributeError, OSError, ValueError):
            return False

    def lift(self, turns=DRAWN):
        """Show the window once what is waiting to be drawn in it is drawn."""
        if not self.down or not self.top.winfo_exists():
            return
        if turns:
            turn(self.top, lambda: self.lift(turns - 1))
            return
        self.down = still_of(self.top).unseen = False
        self._cloak(False)
