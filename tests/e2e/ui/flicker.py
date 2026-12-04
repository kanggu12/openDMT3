"""What the launcher's window shows between one state and the next: every choice of every settings page pressed as a
person presses it, every page opened, while the screen itself is read hundreds of times a second. A pixel that shows
something else than before and after a change is one that flashed.

Two processes of the same file, started by flicker.sh: `drive` is the launcher (Windows' Python and Tk under Wine), which
makes each change and writes when; `watch` reads the virtual screen's own memory (Xvfb's -fbdir) and measures. On Windows
itself (a machine whose screen nobody uses, such as a CI runner's) `watch` reads the desktop as it is shown:

    python flicker.py drive --marks FILE [--lang en] [--size 1180x760] [--pages screen,sound]
    python flicker.py watch --screen FILE|desktop --marks FILE --out DIR [--size 1180x760] [--most MS] [--strips]

For each change: how long the window took to its last change, how many different pictures it showed on the way, and for
how long more than LARGE of it (but for the control that was pressed, whose own new look comes at once) showed neither the one
before, nor the one after, nor a mix of the two. Exit code 1 when
that is longer than `--most` milliseconds for any change: 17, what a display at 60 Hz shows a picture for."""
import argparse
import json
import os
import random
import struct
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path.insert(0, HERE)

# The share of the window's pixels that counts as a flash, and the levels (of 255) a pixel must be off by.
LARGE = 0.002
LEVELS = 24
# How long a change is watched (seconds): every answer it starts (a worker's look at a folder) is in.
WATCHED = 0.9
# And a page's opening, the guide's and the launcher's own first showing, which take longer to be drawn.
OPENED = 1.8


def clock():
    """A time both processes have: the counter on Windows (its time of day goes in steps of 15 ms), the time of day where
    one of them is Wine's and the other the machine's."""
    return time.perf_counter() if CLOCK == "counter" else time.time()


CLOCK = "day"
# The launcher's own window, from nothing to its first page.
FIRST = "the launcher's window, first shown"


# ------------------------------------------------------------------------------------------------- the launcher

def drive(args):
    import shots
    from opendmt3.client import state as st, widgets
    from opendmt3.client.app import NAV, LauncherApp
    from opendmt3.server.services import accounts
    home = tempfile.mkdtemp()
    os.environ["HOME"] = home
    os.environ["OPENDMT3_CONFIG_DIR"] = os.path.join(home, "config")
    rng = random.Random(7)
    table = bytes(rng.randrange(256) for _ in range(256))
    root = os.path.join(home, "Desktop", "TECHNIKA 3", "unpacked", "game")
    shots.make_game(root, table, rng)
    shots.stand_in(root, table)
    s = st.LauncherState()
    s.language, s.game_folder, s.guide_done, s.mode = args.lang, root, True, "this_pc"
    s.last_session = {"seconds": 754, "exit_code": 0, "dumps": 0, "crashed": False, "plays": [
        {"title": shots.LONG_TITLE, "pattern": 3, "score": 987654}]}
    s.save()
    marks = open(args.marks, "w")

    def turn(seconds):
        """The window's own loop for that long, as it runs for a person."""
        app.root.after(int(seconds * 1000), app.root.quit)
        app.root.mainloop()

    def mark(name, began, acted, box=None):
        marks.write(json.dumps({"name": name, "began": began, "acted": acted, "ended": clock(), "box": box}) + "\n")
        marks.flush()

    time.sleep(0.5)
    began = clock()
    app = LauncherApp(s)
    acted = clock()
    turn(2 * OPENED)
    mark(FIRST, began, acted)
    app.root.geometry("%s+0+0" % args.size)
    store = app.players()
    try:
        store.create("NOVA", "pass1234", "DJ NOVA")
        store.create("ORBIT", "pass1234", "DJ ORBIT")
    except accounts.AccountError:
        pass
    finally:
        store.db.close()
    app.state.player = "NOVA"
    app.state.save()
    # A caret that blinks changes the screen with nothing changed.
    app.root.option_add("*insertOffTime", 0)
    # Every page once, its pictures made: what a first visit draws is slower than any later one.
    for page in NAV:
        app.go(page)
        shots.settle(app, 8)

    def change(name, act, watched=WATCHED, control=None):
        # What came before it wholly shown: the last change's fade, a slow machine's desktop.
        turn(0.6 if CLOCK == "counter" else 0.15)
        # Where the pressed control stands: its own new look is there at once, before the rest, as a press is to be
        # answered, and it may stand elsewhere afterwards.
        box = control and [control.winfo_rootx(), control.winfo_rooty(), control.winfo_width(), control.winfo_height()]
        began = clock()
        act()
        acted = clock()
        turn(watched)
        mark(name, began, acted, box)

    def controls():
        return [w for w in shots.widgets_of(app.body.inner)
                if isinstance(w, (widgets.Segmented, widgets.Toggle, widgets.Select)) and w.winfo_ismapped()]

    def row_of(control):
        """The setting row's name a control stands in."""
        while control is not None:
            names = getattr(control, "opendmt3_names", None)
            if names:
                return sorted(names)[0]
            control = control.master
        return "?"

    pages = args.pages.split(",") if args.pages else NAV
    for page in pages:
        app.go(page)
        shots.settle(app, 8)
        done = set()
        while True:
            # The controls as they are now: a change may have made its card again, brought rows or taken them.
            todo = [c for c in controls() if (row_of(c), type(c).__name__) not in done]
            if not todo:
                break
            control = todo[0]
            row = row_of(control)
            done.add((row, type(control).__name__))
            app.body.show(control, 40)
            turn(0.1)
            values = [not control.value, control.value] if isinstance(control, widgets.Toggle) else \
                [key for key, _ in control.options if key != control.value] + [control.value]
            at = (row, type(control))
            for value in values:
                now = [c for c in controls() if (row_of(c), type(c)) == at]
                if not now:
                    break
                if isinstance(control, widgets.Select):
                    # Its list opened, then the choice made in it, as two changes.
                    index = [key for key, _ in now[0].options].index(value)
                    if value == values[0]:
                        change("%s: %s opened" % (page, row), now[0].open)
                    change("%s: %s = %s" % (page, row, value), lambda c=now[0], i=index: c.choose(i))
                else:
                    change("%s: %s = %s" % (page, row, value), lambda c=now[0], v=value: c.set(v, notify=True),
                           control=now[0])
    for page in pages:
        before = NAV[(NAV.index(page) + 1) % len(NAV)]
        app.go(before)
        shots.settle(app, 8)
        # A page may wait for what is read for it (still.WAIT).
        turn(0.8)
        change("open %s" % page, lambda p=page: app.go(p), OPENED)
    if not args.pages:
        whole_window(app, change, shots)
    marks.write("end\n")
    marks.close()
    app.root.destroy()


def whole_window(app, change, shots):
    """What is no setting: a check made again, a player added, the other language, the first-start guide's steps."""
    from opendmt3.client import widgets

    def key(words):
        return [w for w in shots.widgets_of(app.root) if isinstance(w, widgets.Button) and w.winfo_ismapped()
                and w.words == words][0]

    app.go("play")
    shots.settle(app, 8)
    change("PLAY: the check made again", lambda: app.refresh_checks())
    app.go("online")
    shots.settle(app, 8)
    form = [w for w in shots.widgets_of(app.body.inner) if isinstance(w, widgets.Form) and w.winfo_ismapped()][-1]
    for name, words in (("online.id", "LYRA"), ("online.password", "pass1234"), ("online.dj", "DJ LYRA")):
        if name in form.fields:
            form.fields[name].insert(0, words)
    change("ONLINE: a player added", lambda: key(app.words("online.add")).command())
    app.go("about")
    shots.settle(app, 8)
    change("LAUNCHER: the other language", lambda: app.set_language("ko" if app.words.language == "en" else "en"),
           OPENED)
    app.state.guide_done = False
    change("LAUNCHER: the first-start guide", app.show, OPENED)
    for _ in range(4):
        change("guide: step %d" % (app.guide.index + 2), lambda: app.guide.show(app.guide.index + 1))
    change("guide: back", app.guide.back)
    change("guide: the other language", lambda: app.guide._language("en" if app.words.language == "ko" else "ko"))
    change("guide: left for the launcher", lambda: app.guide.finish(play=False), OPENED)


# ---------------------------------------------------------------------------------------------------- the screen

def screen_of(path):
    """The virtual screen's memory as an array of its rows' pixels (an XWD file: its header says where they begin)."""
    import numpy as np
    raw = np.memmap(path, dtype=np.uint8, mode="r")
    head = struct.unpack(">25I", bytes(raw[:100]))
    size, width, height, line, colours = head[0], head[4], head[5], head[12], head[19]
    return np.ndarray((height, line // 4), dtype=np.uint32, buffer=raw, offset=size + 12 * colours)[:, :width]


class Desktop:
    """Windows' desktop as it is shown (its whole first screen), read through its own drawing."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as t
        self.user, self.gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        self.user.SetProcessDPIAware()
        self.w, self.h = self.user.GetSystemMetrics(0), self.user.GetSystemMetrics(1)
        for f, result, taken in (
                (self.user.GetDC, t.HDC, (t.HWND,)), (self.gdi.CreateCompatibleDC, t.HDC, (t.HDC,)),
                (self.gdi.CreateDIBSection, t.HANDLE, (t.HDC, ctypes.c_void_p, t.UINT, ctypes.POINTER(ctypes.c_void_p),
                                                       t.HANDLE, t.DWORD)),
                (self.gdi.SelectObject, t.HANDLE, (t.HDC, t.HANDLE)),
                (self.gdi.BitBlt, t.BOOL, (t.HDC,) + (ctypes.c_int,) * 4 + (t.HDC, ctypes.c_int, ctypes.c_int, t.DWORD))):
            f.restype, f.argtypes = result, taken
        # A picture of 32 bits a pixel, its first row the top one.
        head = struct.pack("<IiiHHIIiiII", 40, self.w, -self.h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        self.screen = self.user.GetDC(None)
        self.memory = self.gdi.CreateCompatibleDC(self.screen)
        self.gdi.SelectObject(self.memory, self.gdi.CreateDIBSection(self.screen, head, 0, ctypes.byref(bits), None, 0))
        import numpy as np
        raw = (ctypes.c_uint32 * (self.w * self.h)).from_address(bits.value)
        self.picture = np.ndarray((self.h, self.w), dtype=np.uint32, buffer=raw)

    def only(self, w, h):
        """That much of it from here on, from its top left corner: less to read, so it is read more often."""
        self.w, self.h = min(w, self.w), min(h, self.h)

    def copy(self):
        # SRCCOPY | CAPTUREBLT: the layered windows too, as a person sees them.
        self.gdi.BitBlt(self.memory, 0, 0, self.w, self.h, self.screen, 0, 0, 0x00CC0020 | 0x40000000)
        self.gdi.GdiFlush()
        return self.picture[:self.h, :self.w] & 0xFFFFFF


def strip(pictures, path, rgb, most=15):
    """A change's pictures side by side, a third of their size, at most `most` of them, each with its time (ms)."""
    from PIL import Image, ImageDraw
    if len(pictures) > most:
        # The first ones and the last, where a change is made.
        pictures = pictures[:most - 1] + pictures[-1:]
    small = [(t, Image.fromarray(rgb(a).astype("uint8"))) for t, a in pictures]
    w, h = small[0][1].width // 3, small[0][1].height // 3
    sheet = Image.new("RGB", (5 * (w + 6), -(-len(small) // 5) * (h + 20)), (40, 40, 40))
    draw = ImageDraw.Draw(sheet)
    for i, (t, picture) in enumerate(small):
        x, y = i % 5 * (w + 6), i // 5 * (h + 20)
        sheet.paste(picture.resize((w, h), Image.LANCZOS), (x, y + 14))
        draw.text((x + 2, y + 1), "%d ms" % t, fill=(255, 255, 255))
    sheet.save(path)


def watch(args):
    import numpy as np
    from PIL import Image
    w, h = (int(x) for x in args.size.split("x"))
    end = clock() + args.limit
    while not os.path.exists(args.marks):
        if clock() > end:
            sys.exit("the launcher wrote nothing")
        time.sleep(0.05)
    screen = Desktop() if args.screen == "desktop" else screen_of(args.screen)[:h, :w]
    marks = open(args.marks)
    frames, rows, partial = [(clock(), screen.copy())], [], ""
    os.makedirs(args.out, exist_ok=True)

    def rgb(a):
        return np.stack([(a >> s) & 255 for s in (16, 8, 0)], axis=-1).astype(np.int16)

    def off(now, before, after):
        """The pixels that are neither the one before, nor the one after, nor on the way from one to the other."""
        low, high = np.minimum(before, after) - LEVELS, np.maximum(before, after) + LEVELS
        return ((now < low) | (now > high)).any(axis=-1)

    def judge(mark):
        """One change's pictures: those from just before it to the last."""
        first = max([i for i, (t, _) in enumerate(frames) if t <= mark["began"]] or [0])
        seen = [f for f in frames[first:] if f[0] <= mark["ended"]]
        before, after = rgb(seen[0][1]), rgb(seen[-1][1])
        flash, most, picture = 0.0, 0.0, None
        left, top, width, height = mark.get("box") or (0, 0, 0, 0)
        for (t, a), (until, _) in zip(seen[1:-1], seen[2:]):
            wrong = off(rgb(a), before, after)
            # The pressed control's own answer is none.
            wrong[max(0, top):top + height, max(0, left):left + width] = False
            share = float(wrong.mean())
            if share > LARGE:
                flash += until - t
            if share > most:
                most, picture = share, a
        name = mark["name"]
        rows.append({"name": name, "pictures": len(seen) - 1, "flash": 1000 * flash, "most": 100 * most,
                     "answered": 1000 * (seen[1][0] - mark["began"]) if len(seen) > 1 else 0.0,
                     "took": 1000 * (seen[-1][0] - mark["began"]) if len(seen) > 1 else 0.0})
        stem = "".join(c if c.isalnum() else "-" for c in name)[:60]
        if args.strips and len(seen) > 1:
            strip([(1000 * (t - mark["began"]), a) for t, a in seen], os.path.join(args.out, "strip-%s.png" % stem), rgb)
        if 1000 * flash > args.most and picture is not None:
            for what, a in (("0before", seen[0][1]), ("1between", picture), ("2after", seen[-1][1])):
                Image.fromarray(rgb(a).astype(np.uint8)).save(os.path.join(args.out, "%s-%s.png" % (stem, what)))

    looks, since = 0, clock()
    while clock() < end:
        now = screen.copy()
        t = clock()
        looks += 1
        if not np.array_equal(now, frames[-1][1]):
            frames.append((t, now))
        line = marks.readline()
        if line:
            partial += line
            if not partial.endswith("\n"):
                continue
            line, partial = partial, ""
            if line == "end\n":
                break
            judge(json.loads(line))
            # Only the picture on show is needed from here on.
            frames[:] = frames[-1:]
            if rows[-1]["name"] == FIRST and args.screen == "desktop":
                # Moved to the corner now: its window alone, with its frame.
                screen.only(w + 24, h + 48)
                frames[:] = [(clock(), screen.copy())]
    else:
        sys.exit("the launcher did not finish in %d s" % args.limit)
    with open(os.path.join(args.out, "flicker.json"), "w") as f:
        json.dump(rows, f, indent=1)
    print("%d changes; the screen read %.0f times a second" % (len(rows), looks / (clock() - since)))
    for r in sorted(rows, key=lambda r: -r["flash"])[:args.list]:
        print("%-62s %3d pictures, %4.0f to %4.0f ms, flashed for %5.1f ms, %5.2f %% of the window at most" % (
            r["name"][:62], r["pictures"], r["answered"], r["took"], r["flash"], r["most"]))
    # A window of its own (the launcher's first showing, a list that drops down) is judged where Windows shows it finished:
    # Wine shows a new window at once, white.
    own = () if args.screen == "desktop" else [r for r in rows if r["name"] == FIRST or r["name"].endswith(" opened")]
    bad = [r for r in rows if r["flash"] > args.most and r not in own]
    print("%d of them flashed for over %g ms" % (len(bad), args.most))
    return 1 if bad else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("what", choices=("drive", "watch"))
    p.add_argument("--marks", required=True)
    p.add_argument("--screen")
    p.add_argument("--out")
    p.add_argument("--lang", default="en")
    p.add_argument("--size", default="1180x760")
    p.add_argument("--pages", default="")
    p.add_argument("--most", type=float, default=17.0)
    p.add_argument("--limit", type=int, default=1500)
    p.add_argument("--list", type=int, default=400)
    p.add_argument("--strips", action="store_true", help="every change's pictures side by side")
    p.add_argument("--counter", action="store_true", help="both processes are Windows' own")
    a = p.parse_args()
    if a.counter:
        CLOCK = "counter"
    sys.exit(drive(a) if a.what == "drive" else watch(a))
