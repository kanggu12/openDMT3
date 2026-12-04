"""Open the launcher on the test container's virtual screen, visit every page and guide step, save a screenshot
of each, and measure the layout: text cut off, controls past the window's edge.

Run inside the opendmt3-ui container only (tests/e2e/ui/run.sh); it refuses anywhere else, because it opens windows.
The game folder is made up: small archives written with a random descriptor table, jackets drawn here, and a
stand-in client the launcher is told is supported. No game file is used.

  python tests/e2e/ui/shots.py --out DIR [--lang en|ko] [--size 1180x760] [--resize]
Exit status 1 when the layout check finds a problem; the problems are printed and written to DIR/problems.txt.
--resize also draws every page at every window width (resize_check): a width the window never finishes drawing at
is a problem.
"""

import argparse
import faulthandler
import io
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time

# Run from the repository root (the container mounts it at /src).
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

from opendmt3.core import game as g  # noqa: E402
from opendmt3.core import safety  # noqa: E402
from opendmt3.core.cabinet import values as choices  # noqa: E402
from opendmt3.client import widgets  # noqa: E402
# The boxes and the room round them (OpenDMTQ's spacing check, on openDMT3's widgets).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spacing  # noqa: E402
# Made-up results as the game sends them, the site's check's.
sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web"))
import results  # noqa: E402
# The composition and the words: keys of one role alike, words centred by their ink, the type's steps (compose.py).
import compose  # noqa: E402
from opendmt3.core.formats import pak  # noqa: E402

SETTINGS = (
    "[setting]\r\nfullscreen=true\r\npopup_style=true\r\nfixed_frame=false\r\nvsync=true\r\n\r\n"
    "screen_width=1280\r\nscreen_height=768\r\n\r\n"
    "sfx_volume=127\r\nbgm_volume=127\r\n\r\nshow_cursor=false\r\nresource_preload=false\r\n\r\n"
    "[FilePath]\r\nrankFilePath = file/\r\nbookkeepingFilePath = file/\r\ngameSettingFilePath = file/\r\n\r\n"
    "[graphics]\r\nfullscene_glow=true\r\nmultipleSample=1\r\n\r\n[test]\r\nPreLoadMovie = false\r\nUseVedio = true\r\n"
).encode("cp949")
NETWORK = b"[setting]\r\n\r\ntryconnet_time=10000\r\n\r\nserverip=203.0.113.9\r\nport=4725\r\n"
# The stage list offers the eight songs below (the card counts only the songs a mode of the game offers), two levels
# each, the second one hidden for every other song as the game hides some.
STAGE = b"stage1,songname,SP,PT,Hid,SP,PT,Hid\r\n" + b"".join(
    b"%d,song%02d,2,1,0,2,2,%d\r\n" % (i + 1, i, i % 2) for i in range(8))
# The song list as the game keeps it (UTF-16, tab-separated, the columns the catalog reads): eight made-up songs, one
# per jacket below, so the guide counts 8 songs and 8 jackets.
SONGS = ("no\tname\tFullName\tGenre\tComposer\tStar_1\tStar_2\tStar_3\tStar_4\tPop_1\tPop_2\tPop_3\tPop_4\r\n"
         + "".join("%d\tsong%02d\tMade-up Song %d\tPop\tComposer %d\t2\t5\t9\t0\t3\t6\t10\t12\r\n" % (i + 1, i, i + 1, i + 1)
                   for i in range(8))).encode("utf-16")


# Each made-up jacket's colours: the deep and the bright end of its ground, and the light of its motif. Eight sets as
# far apart as a game's own jackets are, deep enough under the launcher's white words.
PALETTES = [
    ((22, 30, 88), (58, 160, 255), (214, 246, 255)),
    ((78, 16, 70), (255, 82, 150), (255, 214, 124)),
    ((12, 58, 66), (34, 206, 164), (214, 255, 128)),
    ((74, 18, 18), (255, 104, 58), (255, 230, 164)),
    ((38, 20, 96), (160, 94, 255), (124, 240, 255)),
    ((18, 28, 40), (82, 116, 150), (255, 198, 88)),
    ((92, 28, 4), (255, 168, 34), (255, 248, 206)),
    ((8, 46, 30), (38, 156, 92), (204, 255, 196)),
]


def _sweep(size, angle):
    """A ramp from 0 to 255 across a square at `angle` degrees, with no corner left out."""
    over = int(size * 1.5)
    ramp = Image.linear_gradient("L").resize((over, over), Image.BICUBIC).rotate(angle, Image.BICUBIC)
    # The middle of the turned ramp: no corner of it reaches past the turned square's edges.
    off = (over - size) // 2
    return ramp.crop((off, off, off + size, off + size))


def disc(i):
    """A made-up song's jacket, 256x256 with the round edge and the centre hole the game's have, as a picture in a
    README reads it: finished art, never a placeholder. A sweep of two colours, a motif of its own (rings, shards, a sun
    over lines, or bars round the hole), the song's number set large in the launcher's wide face with "MADE-UP SONG"
    under it, a disc's sheen and a clear ring round the hole; drawn four times as large and made smaller, so its edges
    are smooth. No song's picture and no song's title: the songs are Made-up Song 1 to 8."""
    big = 1024
    dark, bright, light = PALETTES[i % len(PALETTES)]
    rng = random.Random(1000 + i)
    c = big / 2
    # The ground: the deep colour sweeping into the bright one, at an angle of its own.
    ramp = _sweep(big, rng.choice((25, 70, 115, 160, 205, 250, 295, 340)))
    img = Image.composite(Image.new("RGB", (big, big), bright), Image.new("RGB", (big, big), dark), ramp)
    img = img.convert("RGBA")
    motif = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(motif)
    kind = i % 4
    if kind == 0:
        # Rings spreading from a point off the centre, as a sound does.
        ox, oy = c + rng.uniform(-260, 260), c + rng.uniform(-260, 260)
        for n in range(1, 14):
            r = n * 64 + rng.uniform(-10, 10)
            d.ellipse((ox - r, oy - r, ox + r, oy + r), outline=light + (int(150 - n * 8),), width=int(6 + n * 1.5))
    elif kind == 1:
        # Long shards crossing it, as the launcher's own art has; each one's foot and top within reach of the edge.
        for _ in range(7):
            w, lean = rng.uniform(50, 160), rng.uniform(260, 420)
            x0 = rng.uniform(-lean * 0.6, big - w - lean * 0.4)
            colour = (light if rng.random() < 0.5 else bright) + (int(rng.uniform(70, 150)),)
            d.polygon([(x0, big + 40), (x0 + w, big + 40), (x0 + w + lean, -40), (x0 + lean, -40)], fill=colour)
    elif kind == 2:
        # A sun low over lines that close in towards the horizon.
        sun = Image.new("L", (big, big), 0)
        sx, sy, sr = c + rng.uniform(-120, 120), c - rng.uniform(80, 180), rng.uniform(210, 260)
        ImageDraw.Draw(sun).ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=230)
        glow = Image.composite(Image.new("RGBA", (big, big), light + (255,)),
                               Image.new("RGBA", (big, big), bright + (255,)), _sweep(big, 270))
        motif.paste(glow, (0, 0), sun)
        y, step = sy + sr * 0.35, 18.0
        while y < big:
            d.rectangle((0, y, big, y + step * 0.45), fill=dark + (255,))
            y += step
            step *= 1.18
    else:
        # Bars round the hole, as a level meter set in a circle.
        for n in range(64):
            a = 2 * math.pi * n / 64
            h = 60 + 230 * abs(math.sin(n * 0.37 + i)) * rng.uniform(0.5, 1.0)
            x0, y0 = c + 200 * math.cos(a), c + 200 * math.sin(a)
            x1, y1 = c + (200 + h) * math.cos(a), c + (200 + h) * math.sin(a)
            d.line((x0, y0, x1, y1), fill=light + (int(120 + 100 * (h / 290)),), width=18)
    # A soft glow of the motif under it, then the motif itself.
    img = Image.alpha_composite(img, motif.filter(ImageFilter.GaussianBlur(28)))
    img = Image.alpha_composite(img, motif)
    # The song's number, large and wide, low on the disc where the hole does not cut it, a soft shadow under it, and a
    # line of small letters below.
    fonts = os.path.join(os.path.dirname(os.path.abspath(widgets.__file__)), "assets", "fonts")
    number = ImageFont.truetype(os.path.join(fonts, "DMT3Wide-Regular.ttf"), 205)
    small = ImageFont.truetype(os.path.join(fonts, "Pretendard-Bold.ttf"), 46)
    shade = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(shade).text((c, big * 0.845), "%02d" % (i + 1), font=number, anchor="ms", fill=(0, 0, 0, 150))
    img = Image.alpha_composite(img, shade.filter(ImageFilter.GaussianBlur(10)))
    words = ImageDraw.Draw(img)
    words.text((c, big * 0.845), "%02d" % (i + 1), font=number, anchor="ms", fill=(255, 255, 255, 235))
    words.text((c, big * 0.905), "MADE-UP SONG", font=small, anchor="ms", fill=(255, 255, 255, 190))
    # The disc's sheen: a broad soft light from the top left.
    sheen = Image.new("L", (big, big), 0)
    ImageDraw.Draw(sheen).ellipse((-big * 0.35, -big * 0.55, big * 0.75, big * 0.45), fill=70)
    img = Image.composite(Image.new("RGBA", (big, big), (255, 255, 255, 255)), img,
                          sheen.filter(ImageFilter.GaussianBlur(90)))
    # A light rim just inside the round edge.
    edge = 8
    ImageDraw.Draw(img).ellipse((edge + 10, edge + 10, big - edge - 10, big - edge - 10), outline=(255, 255, 255, 80),
                                width=8)
    # The clear ring round the hole: the art shows through it a little, as through a disc's plastic.
    hub, inner = big * 0.16, big * 0.105
    ring = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    r = ImageDraw.Draw(ring)
    r.ellipse((c - hub, c - hub, c + hub, c + hub), fill=(232, 238, 246, 120), outline=(255, 255, 255, 200), width=6)
    r.ellipse((c - inner, c - inner, c + inner, c + inner), outline=(30, 34, 44, 140), width=6)
    img = Image.alpha_composite(img, ring)
    # The disc's shape: round, with the hole open through it.
    shape = Image.new("L", (big, big), 0)
    s = ImageDraw.Draw(shape)
    s.ellipse((edge, edge, big - edge, big - edge), fill=255)
    hole = big * 0.075
    s.ellipse((c - hole, c - hole, c + hole, c + hole), fill=0)
    img.putalpha(shape)
    buf = io.BytesIO()
    img.resize((256, 256), Image.LANCZOS).save(buf, "PNG")
    return buf.getvalue()


def make_game(root, table, rng):
    """A game folder the launcher accepts: stand-in client, settings and stage archives, a disc archive."""
    os.makedirs(os.path.join(root, "pack"))
    os.makedirs(os.path.join(root, "file"))
    with open(os.path.join(root, "Client.exe"), "wb") as f:
        f.write(b"MZ stand-in client")
    with open(os.path.join(root, "file", "game"), "wb") as f:
        f.write(bytes(20))

    def write(name, files):
        template = pak.Header(0x01020304, 0, 2, 0, 0, 0x36, 1, 0)
        key_field = (0x2222).to_bytes(4, "little") + bytes(4)
        pak.write_pak(os.path.join(root, "pack", name + ".pak"), files, table, 0x3C, key_field, template, bytes(32),
                      seed_source=lambda n: rng.randrange(1 << 32).to_bytes(n, "little"))

    write("Config", {"Resource\\Config\\setting.ini": SETTINGS, "Resource\\Config\\networksetting.ini": NETWORK})
    write("DiscInfo", {"Resource\\DiscInfo\\pop_stage_1.csv": STAGE, "Resource\\DiscInfo\\discstock.csv": SONGS})
    write("DiscImg", {"Resource\\DiscImg\\song%02d_0.png" % i: disc(i) for i in range(8)})
    # Stand-ins for the files with the tutorial, the charts, the videos and the previews (only their names are looked
    # at: a copy without them says so).
    for name in [g.TUTORIAL, g.CHARTS] + list(g.VIDEOS) + list(g.PREVIEWS):
        with open(os.path.join(root, "pack", name + ".pak"), "wb") as f:
            f.write(b"stand-in")


def stand_in(root, table):
    """Tell the launcher what each stand-in client is, and give it the made-up table: Client.exe is the PC client as
    released, Modified.exe a modified PC client, Game.exe alone the cabinet's client (which opens nothing here)."""
    def base_client(self):
        path = os.path.join(self.root, "Client.exe")
        return path if os.path.isfile(path) else None

    def table_of(self):
        names = {n.lower(): n for n in os.listdir(self.root)}
        for name, kind in (("client.exe", g.ORIGINAL), ("modified.exe", g.MODIFIED)):
            if name in names:
                self.client = (os.path.join(self.root, names[name]), kind)
                return table
        raise g.GameError("The cabinet's client: does not work here, the PC client is needed.",
                          "error.game.cabinet_client")

    g.Game.base_client = base_client
    g.Game.table = table_of


def seven_zip(args, cwd):
    """The official 7-Zip of the test machine (tests/e2e/ui/Dockerfile), quiet."""
    subprocess.run([os.environ.get("OPENDMT3_7ZIP", "7zz"), args[0], "-bso0", "-bsp0"] + args[1:], cwd=cwd, check=True)


def make_intake(desktop, downloads, table, rng):
    """Every form a player may bring, made up, where the search looks: game folders on the Desktop that the guide must
    tell apart (one damaged, the cabinet's, a modified PC client, one without its videos, its previews, the file with
    the tutorial or the file with the charts, one an earlier PLAY changed), and in Downloads an
    archive of each kind (whole, split, with its names behind a password, inside another, a part missing, cut short).
    Returns {name: path} of what the checks press on."""
    made = {}
    # A copy whose song list's file was only partly copied (it cannot be read).
    half = os.path.join(desktop, "Unfinished copy", "game")
    make_game(half, table, rng)
    with open(os.path.join(half, "pack", "DiscInfo.pak"), "r+b") as f:
        f.truncate(48)
    # The cabinet's folder: its own client alone.
    cabinet = os.path.join(desktop, "Venue cabinet", "game")
    make_game(cabinet, table, rng)
    os.replace(os.path.join(cabinet, "Client.exe"), os.path.join(cabinet, "Game.exe"))
    # A modified PC client: played as it is.
    modified = os.path.join(desktop, "Version modified", "game")
    make_game(modified, table, rng)
    os.replace(os.path.join(modified, "Client.exe"), os.path.join(modified, "Modified.exe"))
    # A copy without the videos: it plays, songs without them (measured on the real client).
    novideo = os.path.join(desktop, "Without videos", "game")
    make_game(novideo, table, rng)
    for name in g.VIDEOS:
        os.remove(os.path.join(novideo, "pack", name + ".pak"))
    # A copy without the file with the tutorial: the game stops at the tutorial (measured), so it does not play here.
    untaught = os.path.join(desktop, "Without tutorial", "game")
    make_game(untaught, table, rng)
    os.remove(os.path.join(untaught, "pack", g.TUTORIAL + ".pak"))
    # A copy without the previews: it plays, the song select shows none (measured).
    unpreviewed = os.path.join(desktop, "Without previews", "game")
    make_game(unpreviewed, table, rng)
    os.remove(os.path.join(unpreviewed, "pack", g.PREVIEWS[0] + ".pak"))
    # A copy without the file with the charts: the game stops when a song starts (measured).
    unscored = os.path.join(desktop, "Without charts", "game")
    make_game(unscored, table, rng)
    os.remove(os.path.join(unscored, "pack", g.CHARTS + ".pak"))
    # A folder an earlier PLAY changed: its backup list names a file that is not its original any more.
    played = os.path.join(desktop, "Was played before", "game")
    make_game(played, table, rng)
    os.makedirs(os.path.join(played, "backup", "pack"))
    with open(os.path.join(played, "pack", "Config.pak"), "rb") as f:
        original = f.read()
    with open(os.path.join(played, "backup", "pack", "Config.pak"), "wb") as f:
        f.write(original)
    with open(os.path.join(played, "pack", "Config.pak"), "ab") as f:
        f.write(b"changed by a stand-in PLAY")
    import hashlib
    import json
    with open(os.path.join(played, "backup", "openDMT3.json"), "w") as f:
        json.dump({"version": 1, "folders": [], "files": {"pack/Config.pak": {
            "existed": True, "sha256": hashlib.sha256(original).hexdigest()}}}, f)
    made["played"] = played
    # The archives, of a made-up game folder named as people name theirs.
    src = tempfile.mkdtemp()
    make_game(os.path.join(src, "TECHNIKA 3"), table, rng)
    # A file of random bytes, as the game's videos are (they do not compress): enough for a split archive's parts.
    with open(os.path.join(src, "TECHNIKA 3", "pack", "filler.pak"), "wb") as f:
        f.write(bytes(rng.randrange(256) for _ in range(300000)))
    os.makedirs(downloads, exist_ok=True)
    seven_zip(["a", "-t7z", os.path.join(downloads, "technika3-copy.7z"), "TECHNIKA 3"], src)
    made["archive"] = os.path.join(downloads, "technika3-copy.7z")
    # A zip, whose song list's files come out at once: the search still says it from its listing alone (no songs).
    seven_zip(["a", "-tzip", os.path.join(downloads, "technika3-zip.zip"), "TECHNIKA 3"], src)
    seven_zip(["a", "-t7z", "-v100k", os.path.join(downloads, "technika3-parts.7z"), "TECHNIKA 3"], src)
    seven_zip(["a", "-t7z", "-pmade-up-1", "-mhe=on", os.path.join(downloads, "djmax-locked.7z"), "TECHNIKA 3"], src)
    made["locked"] = os.path.join(downloads, "djmax-locked.7z")
    seven_zip(["a", "-tzip", "-mx0", os.path.join(downloads, "dmt3-wrapped.zip"), "technika3-copy.7z"], downloads)
    gap = os.path.join(downloads, "parts")
    os.makedirs(gap)
    seven_zip(["a", "-t7z", "-v100k", os.path.join(gap, "technika3-gap.7z"), "TECHNIKA 3"], src)
    os.remove(os.path.join(gap, "technika3-gap.7z.002"))
    with open(made["archive"], "rb") as f:
        whole = f.read()
    # Cut short, as a download that stopped.
    with open(os.path.join(downloads, "technika3-broken.7z"), "wb") as f:
        f.write(whole[:len(whole) // 2])
    made["broken"] = os.path.join(downloads, "technika3-broken.7z")
    # openDMT3's own portable zip, renamed as a player may: its program and a library's .zip inside, as the real one
    # holds them. The search never offers it: it is not on the list at all.
    import zipfile
    made["own"] = os.path.join(downloads, "dmt3-launcher.zip")
    with zipfile.ZipFile(made["own"], "w") as zf:
        for name in (".portable", "openDMT3.exe", "Update.exe", "current/openDMT3.exe",
                     "current/_internal/base_library.zip"):
            zf.writestr(name, b"made up")
    shutil.rmtree(src)
    return made


def widgets_of(widget):
    yield widget
    for child in widget.winfo_children():
        yield from widgets_of(child)


def wrap_of(w):
    """A label's wrap width in pixels (Tk returns a screen distance object)."""
    return int(w.winfo_fpixels(str(w.cget("wraplength"))))


def words_of(w):
    """What a widget shows, for a problem's line: a label's words, a button's, a picture's words, or nothing."""
    try:
        # A label's words; a field's and a drop-down's are what is typed or chosen in it.
        text = w.cget("text") if w.winfo_class() == "Label" else (
            w.get() if w.winfo_class() in ("Entry", "TCombobox") else "")
    except Exception:  # noqa: BLE001  (a widget with no text option)
        text = ""
    # A button keeps its words on itself (widgets.Button), a plate or menu entry beside its picture.
    return (text or getattr(w, "words", None) or "")[:60]


def scroll_area_of(child):
    """The page's scroll area (widgets.ScrollArea) whose content frame `child` is, or None."""
    canvas = child.master
    area = getattr(canvas, "master", None)
    # Only the scroll area's own content frame scrolls: any other window on a canvas stays where it is drawn.
    return area if isinstance(area, widgets.ScrollArea) and area.inner is child else None


def scrolls_to(area, w):
    """True when the scroll area can bring the whole of `w`, somewhere in its content, into view: the content's
    scroll region holds the widget's box, and when the content is taller than the area its scroll bar is on screen
    (the bar is how a person sees there is more, and the way in without a wheel)."""
    region = str(area.canvas.cget("scrollregion")).split()
    if len(region) != 4:
        # No region at all: the canvas scrolls nowhere.
        return False
    first, last = area.canvas.yview()
    if (first > 0 or last < 1) and not area.bar.winfo_ismapped():
        # More content than the area shows, and nothing on screen to say so or to scroll with.
        return False
    # The content frame sits under the page's head on the canvas (widgets.ScrollArea.set_head): its own pixels are the
    # region's below that.
    top = area.canvas.coords(area._window)[1] + w.winfo_rooty() - area.inner.winfo_rooty()
    bottom = top + w.winfo_height()
    # A pixel either way: Tk rounds the region's edges to whole pixels.
    return float(region[1]) - 1 <= top and bottom <= float(region[3]) + 1


def hidden(app, name, problems):
    """Content hidden past the window's bottom edge, or under what lies over it, with no way to scroll to it.

    Three kinds: a widget whose box runs below what the boxes around it show (each box shows only what lies inside
    it), where no scroll area can bring it up; a widget its row had no room left for at all (pack and grid then
    unmap it, so a check of what shows never meets it); a label, field or button squeezed shorter than its own
    words. A page in the scroll area (widgets.ScrollArea) that is taller than the window is none of them: it scrolls.
    Returns how many widgets it looked at, so a check that looks at nothing never passes for one that found nothing.
    """
    import tkinter as tk
    root = app.root
    looked = 0
    for w in widgets_of(root):
        if w is root:
            continue
        cls = w.winfo_class()
        if not w.winfo_ismapped():
            parent = w.master
            # Managed by pack or grid in a box on screen, yet not on screen itself: its box had no room left for it.
            # (A widget taken away on purpose, as the scroll bar of a page that fits, is managed by nothing.)
            if w.winfo_manager() in ("pack", "grid") and parent is not None and parent.winfo_ismapped():
                problems.append("%s: no room left for it, past the bottom with no way to scroll to it: %s %r"
                                % (name, cls, words_of(w)))
            continue
        if cls in ("Frame", "Toplevel"):
            # A box shows what is in it; what it holds is measured widget by widget.
            continue
        looked += 1
        content_sized = isinstance(w, (tk.Label, tk.Entry, widgets.Button)) or cls == "TCombobox"
        if content_sized and w.winfo_reqheight() > w.winfo_height() + 2:
            # Its box gave it less height than its words or picture need: the foot of them is cut.
            problems.append("%s: cut at its foot, with no way to scroll to it: %s %r (needs %d px, has %d)"
                            % (name, cls, words_of(w), w.winfo_reqheight(), w.winfo_height()))
        # The lowest line any box around it shows, up to the page's scroll area when that can bring the widget up.
        bottom = w.winfo_rooty() + w.winfo_height()
        edge = None
        child, box = w, w.master
        while box is not None:
            area = scroll_area_of(child)
            if area is not None and scrolls_to(area, w):
                # The page scrolls to it; whether the scroll area itself shows is measured as a widget of its own.
                break
            under = box.winfo_rooty() + box.winfo_height()
            edge = under if edge is None else min(edge, under)
            child, box = box, box.master
        if edge is not None and bottom > edge + 1:
            problems.append("%s: hidden below with no way to scroll to it: %s %r (%d of its %d px under the edge)"
                            % (name, cls, words_of(w), bottom - max(edge, w.winfo_rooty()), w.winfo_height()))
        # A scroll area's own canvas holds the page, which scrolls (the widgets on it are measured one by one).
        page_canvas = isinstance(w.master, widgets.ScrollArea) and w is w.master.canvas
        if (cls == "Canvas" and not isinstance(w, (widgets.Button, widgets.SlimBar)) and not page_canvas
                and w.winfo_manager() != "place" and w.find_all()):
            # A drawing of its own (the page's header and its line of words): nothing drawn past its foot. The
            # pictures of buttons and the scroll bar fit by their making; a dialog (placed over the window) measures
            # its own panel (Dialog.layout_problems).
            drawn = w.bbox(*w.find_all())
            if drawn and drawn[3] > w.winfo_height() + 2:
                problems.append("%s: drawn past its foot, with no way to scroll to it: %d px of a %d px canvas"
                                % (name, drawn[3] - w.winfo_height(), w.winfo_height()))
    return looked


def rail_problems(app, name, problems):
    """The menu column (widgets.Rail): its list of names (or the guide's steps) ends above the foot placed over the
    column (the status, a report and PLAY, or Skip, Back and Next), with the column's room between, at every window
    height and however many rows the status line wraps to; and the foot stands under the mark. The foot is placed
    (Tk's place), so the hidden check, which follows the boxes round each widget, never sees the two overlap."""
    for rail in [w for w in widgets_of(app.root) if isinstance(w, widgets.Rail)]:
        foot = rail.foot
        if foot is None or not foot.winfo_ismapped() or not rail.winfo_ismapped():
            continue
        RAILS.append(name)
        listed = rail.list.winfo_rooty() + rail.list.winfo_height()
        top = foot.winfo_rooty()
        if listed > top:
            problems.append("%s: the menu column's names run %d px under its foot" % (name, listed - top))
        if top < rail.brand.winfo_rooty() + rail.brand.winfo_height():
            problems.append("%s: the menu column's foot reaches over its mark" % name)
        # Each name's box inside the list as drawn (the pointer and the keyboard find the names by them).
        for key, (_x0, _y0, _x1, y1) in rail.list.boxes.items():
            if y1 > rail.list.winfo_height() + 1:
                problems.append("%s: the menu's %s drawn past the list's foot" % (name, key))


def lit_problems(app, name, problems):
    """One lit main action on a screen, as OpenDMTQ's launcher has it: PLAY while it can go (the column's, or the
    guide's last step's), or else the page's main button (Connect, Sign in, Add a player, an update), or the guide's
    Next once the step can go on; never two at once. Not while a dialog is over the window (it has its own)."""
    if getattr(app, "dialog", None) is not None:
        return
    lit = []
    for w in widgets_of(app.root):
        try:
            if not w.winfo_ismapped() or not w.winfo_viewable():
                continue
        except Exception:  # noqa: BLE001  (a widget going while it was looked at)
            continue
        if isinstance(w, widgets.Button) and w.enabled and w.kind == "primary":
            lit.append("the button %r" % w.words)
    play = getattr(app, "play_button", None)
    if play is not None and play.winfo_exists() and play.winfo_viewable() and app.play_lit():
        lit.append("PLAY")
    guide = getattr(app, "guide", None)
    if guide is not None and guide.play_slab.winfo_viewable() and app.ready():
        lit.append("the guide's PLAY")
    LIT_LOOKS.append(name)
    if len(lit) > 1:
        problems.append("%s: %d main actions lit at once: %s" % (name, len(lit), ", ".join(lit)))


def screen_reader():
    """The screen's pixels as the X server (or Windows) shows them now: a function of (x, y), None off the screen."""
    if sys.platform == "win32":
        from PIL import ImageGrab
        picture = ImageGrab.grab(all_screens=True).convert("RGB")
    else:
        path = os.path.join(tempfile.gettempdir(), "opendmt3-screen.png")
        subprocess.run(["import", "-window", "root", path], check=True)
        picture = Image.open(path).convert("RGB")
        picture.load()
    return lambda x, y: picture.getpixel((x, y)) if 0 <= x < picture.width and 0 <= y < picture.height else None


def on_screen(widget):
    """Whether `widget` stands whole inside its page's visible area (a small window's page scrolled to it)."""
    area = widget
    while area is not None and not isinstance(area, widgets.ScrollArea):
        area = area.master
    if area is None:
        return True
    top = area.canvas.winfo_rooty()
    return top <= widget.winfo_rooty() and widget.winfo_rooty() + widget.winfo_height() <= (
        top + area.canvas.winfo_height())


def sign_in_card_whole(inside, label, problems):
    """The card that holds the sign-in (`inside`: its form, or a banned account's key; Where you play's group), whole
    on the screen with its page at the top: its fields, what it says, Remember my ID and its key seen without
    scrolling, at every size."""
    made = inside
    while made is not None and not isinstance(made, widgets.Card):
        made = made.master
    area = made
    while area is not None and not isinstance(area, widgets.ScrollArea):
        area = area.master
    if made is None or area is None:
        problems.append("%s: the sign-in is on no card of a page" % label)
        return
    scrolled = area.canvas.canvasy(0)
    if scrolled > 0 or not on_screen(made):
        problems.append("%s: the sign-in's card is not whole on the screen without scrolling (its foot at %d, the "
                        "page's at %d, scrolled %d)" % (label, made.winfo_rooty() + made.winfo_height(),
                                                         area.canvas.winfo_rooty() + area.canvas.winfo_height(),
                                                         scrolled))


def tab_walk(start, count):
    """The widgets Tab goes through from `start`, as Tk's own Tab does (tk_focusNext), until it comes round."""
    walk, at = [], start
    for _ in range(count):
        at = at.tk_focusNext()
        if at is None or at in walk or at is start:
            break
        walk.append(at)
    return walk


def signin_ways_check(app, out, tag, problems):
    """ONLINE's sign-in where the server offers its other ways in (its status says so: made up here, no network, and
    no browser opened): Sign in in the browser and Sign in on another device beside Sign in; the browser way waiting,
    Cancel in the form's line stopping it; the code's dialog with the address and its QR code (dark on white), Cancel
    closing it and the form back. Each shot and measured (SIGN-32, SIGN-33)."""
    import webbrowser
    from opendmt3.client import dialogs, signing_in
    w = app.words
    kept = (app.state.mode, app.state.server_url, app.state.remote)
    real = (signing_in.BrowserWay, signing_in.CodeWay, webbrowser.open)
    base = "http://192.168.0.10:4730"
    opened, waited = [], []

    class Browser:
        """The browser way made up: its address given, the wait held until Cancel."""

        def __init__(self, url, language="en"):
            pass

        def start(self):
            return base + "/signin/launcher?state=made-up"

        def wait(self, cancelled=None, **_):
            waited.append("browser")
            cancelled.wait(30)
            raise signing_in.Cancelled()

    class Code:
        """The code way made up: a code a person types on another device, the wait held until Cancel."""

        def __init__(self, url):
            pass

        def start(self):
            return {"user_code": "BCDF-GHJK", "address": base + "/code",
                    "address_with_code": base + "/code?code=BCDFGHJK", "interval": 5, "expires_in": 600}

        def wait(self, cancelled=None, **_):
            waited.append("code")
            cancelled.wait(30)
            raise signing_in.Cancelled()

    def sign_in_form():
        made = [x for x in widgets_of(app.root) if isinstance(x, widgets.Form) and "online.id" in x.fields
                and "online.dj" not in x.fields and x.winfo_ismapped()]
        return made[0] if made else None

    def key(words):
        found = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
                 and x.words == words]
        return found[0] if found else None

    try:
        signing_in.BrowserWay, signing_in.CodeWay = Browser, Code
        # A browser never opens from the run: the address is noted instead.
        webbrowser.open = lambda address, *a, **k: opened.append(address) or True
        app.state.mode, app.state.server_url = "server", base
        app.state.remote = {"game": "192.168.0.10:4725", "version": "0.7.0",
                            "sign_in": {"browser": True, "code": True}}
        app.state.save()
        app.refresh_checks()
        app.go("online")
        settle(app)
        label = "%s_online-signin-ways" % tag
        form = sign_in_form()
        browser_key, code_key = key(w("online.signin.browser")), key(w("online.signin.code"))
        if form is None or browser_key is None or code_key is None:
            problems.append("%s: no Sign in in the browser and Sign in on another device beside Sign in where the "
                            "server offers them" % label)
            return
        shot(app, out, label)
        measure(app, label, problems)
        sign_in_card_whole(form, label, problems)
        # The browser way: the address handed to the system's browser, the form waiting with Cancel in its line.
        label = "%s_online-signin-browser" % tag
        browser_key.press()
        end = time.time() + 5
        while time.time() < end and "browser" not in waited:
            app.root.update()
            time.sleep(0.02)
        wait_out(app, 0.4)
        shot(app, out, label)
        measure(app, label, problems)
        form = sign_in_form()
        if browser_key.busy_now is not True or form is None or not (form.submit_button.enabled is False
                                                                     and not form.submit_button.busy_now):
            problems.append("%s: the browser's key does not show it works, or the form's own key can be pressed"
                            % label)
        if not opened or form is None or form.line.text != w("online.browser.waiting") or form.line.link is None:
            problems.append("%s: the browser way does not open the address and wait with Cancel in the form's line "
                            "(%r)" % (label, form.line.text if form is not None else None))
        else:
            form.line.link.event_generate("<Button-1>")
            wait_out(app, 0.6)
            if form.line.winfo_ismapped() or form.fields["online.id"].enabled is False:
                problems.append("%s: Cancel does not give the form back" % label)
        # The code way: its dialog shot as it opens, then Cancel.
        label = "%s_online-signin-code" % tag
        seen = {}

        def look(left=100):
            dialog = app.dialog
            if not isinstance(dialog, dialogs.CodeDialog):
                if left:
                    app.root.after(100, lambda: look(left - 1))
                else:
                    problems.append("%s: Sign in on another device opened no dialog" % label)
                return
            seen["dialog"] = dialog
            dialog.canvas.event_generate("<Motion>", x=2, y=2, warp=True)
            wait_out(app, 0.4)
            shot(app, out, label)
            problems.extend("%s: %s" % (label, p) for p in dialog.layout_problems())
            # The QR code over the panel's picture (drawn under it, it would not show).
            stack, panel, qr = (dialog.canvas.find_all(), dialog.canvas.find_withtag("panel"),
                                dialog.canvas.find_withtag("qr"))
            if not qr or not panel or stack.index(qr[0]) < stack.index(panel[0]):
                problems.append("%s: the QR code is not drawn over the dialog's panel" % label)
            click_button(dialog, 0)

        app.root.after(300, look)
        key(w("online.signin.code")).press()
        end = time.time() + 15
        while time.time() < end and "dialog" not in seen:
            app.root.update()
            time.sleep(0.02)
        wait_out(app, 0.6)
        form = sign_in_form()
        if "dialog" in seen and (app.dialog is not None or form is None or not form.fields["online.id"].enabled):
            problems.append("%s: Cancel does not close the code's dialog and give the form back" % label)
    finally:
        signing_in.BrowserWay, signing_in.CodeWay, webbrowser.open = real
        app.state.mode, app.state.server_url, app.state.remote = kept
        app.state.save()
        app.refresh_checks()


def signin_states_check(app, out, tag, problems):
    """ONLINE's sign-in card as a server answers it (remote.sign_in made up here: no network), in each state a person
    meets: the key busy while the server is asked, a wrong ID or password, a server that does not answer, too many
    tries and a banned account. Each is shot and measured, and must say its own words in their own place: a wrong ID
    or password in one sentence under the password (emptied, the ID kept), the server's trouble and too many tries in
    the form's line above the key (the former with the way to the connection test), a ban on its plate with the
    owner's reason and Sign in with another ID, which brings the form back."""
    import threading
    from opendmt3.client import remote
    w = app.words
    kept = (app.state.mode, app.state.server_url, app.state.remote)
    real = remote.sign_in
    base = "http://192.168.0.10:4730"
    answers = (
        ("wrong", remote.RemoteError("wrong", code="wrong_sign_in", key="error.api.wrong_sign_in")),
        ("unreachable", remote.RemoteError("unreachable", key="error.remote.unreachable", base=base)),
        ("too-many", remote.RemoteError("too many", code="too_many_tries", key="error.api.too_many_tries")),
        # Something answers there, but no site: the game's port typed for the site's.
        ("not-a-site", remote.RemoteError("not a site", key="error.remote.not_a_site", base=base)),
        ("banned", remote.RemoteError("banned", code="banned", key="error.api.banned",
                                      reason="Played on another person's card.")))

    def sign_in_form():
        made = [x for x in widgets_of(app.root) if isinstance(x, widgets.Form) and "online.id" in x.fields
                and "online.dj" not in x.fields and x.winfo_ismapped()]
        return made[0] if made else None

    try:
        app.state.mode, app.state.server_url = "server", base
        app.state.remote = {"game": "192.168.0.10:4725", "version": "0.3.0"}
        app.state.save()
        app.refresh_checks()
        for name, error in (("busy", None),) + answers:
            app.go("online")
            settle(app)
            form = sign_in_form()
            label = "%s_online-signin-%s" % (tag, name)
            if form is None:
                problems.append("%s: no sign-in form on ONLINE while connected and not signed in" % label)
                return
            if name == "busy":
                # Tab goes as the screen reads: the connection test's key at the group's title,
                # the choice of where you play under it, then the sign-in's ID and its key.
                tests = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
                         and x.words in (w("server_test.run"), w("server_test.again"))]
                walk = tab_walk(tests[0], 60) if tests else []
                seg = [x for x in walk if isinstance(x, widgets.Segmented)]
                key, entry = form.submit_button, form.fields["online.id"].entry
                if not tests or key not in walk or entry not in walk or not seg or not (
                        walk.index(seg[0]) < walk.index(entry) < walk.index(key)):
                    problems.append("%s: Tab from the connection test's key does not go as the screen reads: Where you "
                                    "play, the sign-in's ID, its key (%s)" % (label, [x.winfo_class() for x in walk]))
            form.fields["online.id"].delete(0, "end")
            form.fields["online.id"].insert(0, "NOVA")
            form.fields["online.password"].delete(0, "end")
            form.fields["online.password"].insert(0, "pass1234")
            asked = threading.Event()
            release = threading.Event()

            def made_up(url, login_id, password, error=error):
                asked.set()
                if error is None:
                    # Held while the shot is taken: the key's stripes, the fields waiting.
                    release.wait(10)
                    raise remote.RemoteError("wrong", code="wrong_sign_in", key="error.api.wrong_sign_in")
                raise error

            remote.sign_in = made_up
            # Enter in the password, as a person signs in.
            form.fields["online.password"].entry.focus_force()
            form.fields["online.password"].entry.event_generate("<Return>")
            end = time.time() + 5
            while time.time() < end and not asked.is_set():
                app.root.update()
                time.sleep(0.02)
            if error is None:
                wait_out(app, 0.4)
                shot(app, out, label)
                measure(app, label, problems)
                sign_in_card_whole(form, label, problems)
                if not form.submit_button.busy_now or form.fields["online.id"].enabled:
                    problems.append("%s: while the server is asked, the key does not show it works or the fields "
                                    "can be typed in" % label)
                release.set()
            wait_out(app, 0.6)
            if error is None:
                continue
            shot(app, out, label)
            measure(app, label, problems)
            form = sign_in_form()
            if form is not None:
                sign_in_card_whole(form, label, problems)
            if name == "banned":
                texts = [x.cget("text") for x in widgets_of(app.root)
                         if isinstance(x, widgets.tk.Label) and x.winfo_ismapped()]
                keys = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
                        and x.words == w("online.banned.other")]
                if form is not None or "Played on another person's card." not in texts or not keys:
                    problems.append("%s: a banned account's plate with the owner's reason and Sign in with another ID "
                                    "does not stand in place of the form" % label)
                else:
                    sign_in_card_whole(keys[0], label, problems)
                    keys[0].press()
                    wait_out(app, 0.4)
                    again = sign_in_form()
                    if again is None or again.fields["online.id"].get():
                        problems.append("%s: Sign in with another ID does not bring the form back with the ID empty"
                                        % label)
                continue
            if form is None:
                problems.append("%s: the sign-in form went after the server refused" % label)
                continue
            said = {k: e.text for k, e in form.errors.items() if e.winfo_ismapped() and e.tone == "bad"}
            if name == "wrong":
                if said != {"online.password": w("online.signin.wrong")} or form.line.winfo_ismapped():
                    problems.append("%s: a wrong ID or password is not said in one sentence under the password (%r)"
                                    % (label, said))
                if form.fields["online.password"].get() or form.fields["online.id"].get() != "NOVA":
                    problems.append("%s: the password is not emptied, or the ID not kept" % label)
                if not on_screen(form.errors["online.password"]):
                    problems.append("%s: what is wrong is under the window's foot, the page not scrolled to it"
                                    % label)
            else:
                wanted = w.error(error)
                if said or not form.line.winfo_ismapped() or form.line.text != wanted or form.line.tone != "bad":
                    problems.append("%s: the form's line above the key does not say %r (%r, fields %r)"
                                    % (label, wanted, form.line.text, said))
                if form.line.winfo_ismapped() and not on_screen(form.line):
                    problems.append("%s: the form's line is under the window's foot, the page not scrolled to it"
                                    % label)
                server_trouble = name in ("unreachable", "not-a-site")
                if (form.line.link is not None) != server_trouble:
                    problems.append("%s: the way to the connection test is %s" % (
                        label, "missing" if server_trouble else "offered for an account's trouble"))
        # Connected with nobody signed in, the address is folded into the sign-in's first line: Change there opens it
        # as it is before connecting, the keyboard on the address chosen whole, and no sign-in until a server answers.
        app.go("online")
        settle(app)
        label = "%s_online-signin-change" % tag
        servers = [x for x in widgets_of(app.root) if isinstance(x, widgets.Form) and "address" in x.fields
                   and x.winfo_ismapped()]
        change = [x for x in widgets_of(app.root) if isinstance(x, widgets.tk.Label) and x.winfo_ismapped()
                  and x.cget("text") == w("online.server.change")]
        if servers or not change:
            problems.append("%s: the address is not folded into the sign-in's line, or that line has no Change"
                            % label)
        else:
            change[0].event_generate("<Button-1>")
            settle(app)
            shot(app, out, label)
            measure(app, label, problems)
            servers = [x for x in widgets_of(app.root) if isinstance(x, widgets.Form) and "address" in x.fields
                       and x.winfo_ismapped()]
            if not servers or app.root.focus_get() is not servers[0].fields["address"].entry \
                    or not servers[0].fields["address"].entry.selection_present():
                problems.append("%s: Change does not open the address with the keyboard on it, chosen "
                                "whole" % label)
            if sign_in_form() is not None:
                problems.append("%s: the sign-in to the server being changed still shows" % label)
    finally:
        app.server_open = None
        remote.sign_in = real
        app.state.mode, app.state.server_url, app.state.remote = kept
        app.state.save()
        app.refresh_checks()
        settle(app)


def server_test_check(app, out, tag, problems):
    """ONLINE's Connection test card (client/server_test.py) in each state a player meets, against made-up servers
    on this machine (tests/client/test_server_test.py's): not run yet, under way, every step passed, nothing
    answering, another openDMT3 version, the game's port closed, and a sign-in the server no longer takes. Each is
    shot and measured; the card must show the outcome the steps came to, and Copy the result must copy it."""
    from opendmt3.client import server_test
    from tests.client.test_server_test import MadeUpServer, free_port
    kept = (app.state.mode, app.state.server_url, app.state.remote)
    cases = (("passed", {}, "good", 0), ("site-none", None, None, 3), ("version", {"version": "9.9.0"}, None, 3),
             ("game-closed", {"game_open": False}, None, 4), ("signed-out", {}, "old", 5))
    try:
        app.state.mode = "server"
        app.server_test = None
        for name, made, token, code in cases:
            server = MadeUpServer(**made) if made is not None else None
            try:
                url = server.url if server is not None else "http://127.0.0.1:%d" % free_port()
                app.state.server_url = url
                app.state.remote = {"game": "127.0.0.1:%d" % (server.game_port if server else 4725),
                                    "version": "0.3.1"}
                if token:
                    app.state.remote.update(login_id="NOVA", dj_name="DJ NOVA", card="1" * 20, token=token)
                # The ready check and PLAY as they stand for this server.
                app.refresh_checks()
                app.go("online")
                settle(app)
                if name == "passed":
                    # Before a test: its key at Where you play's title, no card of its own yet.
                    from opendmt3.client import i18n
                    named = i18n.english_of(app.words("server_test")).upper()
                    cards = [x for x in widgets_of(app.root) if isinstance(x, widgets.Card) and x.winfo_ismapped()
                             and x.tab is not None and x.tab.words == named]
                    if cards:
                        problems.append("%s_online-test-idle: the connection test has a card before any test ran"
                                        % tag)
                    shot(app, out, "%s_online-test-idle" % tag)
                    measure(app, "%s_online-test-idle" % tag, problems)
                run = [b for b in widgets_of(app.root) if isinstance(b, widgets.Button)
                       and b.words in (app.words("server_test.run"), app.words("server_test.again"))]
                if not run:
                    problems.append("%s: no Test the connection on ONLINE" % tag)
                    return
                run[0].press()
                if name == "passed":
                    # Under way: the first steps' lamps, the others waiting.
                    app.root.update()
                    shot(app, out, "%s_online-test-running" % tag)
                end = time.time() + 15
                while time.time() < end and (app.server_test or {}).get("running", True):
                    app.root.update()
                    time.sleep(0.05)
                settle(app)
                # The card's steps and outcome in view: it is the page's last card.
                app.body.canvas.yview_moveto(1.0)
                app.root.update()
                label = "%s_online-test-%s" % (tag, name)
                shot(app, out, label)
                measure(app, label, problems)
                steps = (app.server_test or {}).get("steps", [])
                if server_test.exit_code(steps) != code:
                    problems.append("%s: the connection test came to %s, not exit %d"
                                    % (label, [s.state for s in steps], code))
                said = labels(app)
                outcome = server_test.as_text(steps, app.words).split("\n")[-1]
                if outcome not in said:
                    problems.append("%s: the card does not say %r" % (label, outcome))
                if name == "signed-out":
                    # The server no longer takes the sign-in: forgotten, the sign-in card gives way to its
                    # form with the ID kept, and PLAY says why it cannot start.
                    forms = [x for x in widgets_of(app.root) if isinstance(x, widgets.Form) and "online.id" in x.fields
                             and "online.dj" not in x.fields]
                    if (app.state.remote or {}).get("token") or not forms:
                        problems.append("%s: the sign-in the server refused is still kept, or no sign-in form shows"
                                        % label)
                    elif forms[0].fields["online.id"].get() != "NOVA":
                        problems.append("%s: the sign-in form does not keep the ID (%r)"
                                        % (label, forms[0].fields["online.id"].get()))
                    if app.play_lit():
                        problems.append("%s: PLAY is lit after the server refused the sign-in" % label)
                    # Remember my ID as the person left it: never ticked, it shows unticked.
                    ticks = [x for x in widgets_of(forms[0]) if isinstance(x, widgets.Tick)] if forms else []
                    if ticks and ticks[0].value:
                        problems.append("%s: Remember my ID shows ticked though the player never ticked it" % label)
                if name == "game-closed":
                    # A key on the card's foot, pressed as a person presses it.
                    copy = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button)
                            and x.words == app.words("server_test.copy")]
                    if copy:
                        copy[0].press()
                        app.root.update()
                        if str(server.game_port) not in app.root.clipboard_get():
                            problems.append("%s: Copy the result did not copy the steps" % label)
                    else:
                        problems.append("%s: no Copy the result" % label)
            finally:
                if server is not None:
                    server.close()
    finally:
        app.state.mode, app.state.server_url, app.state.remote = kept
        app.server_test = None
        app.state.save()
        # The ready check as it stands for the state put back (a refused sign-in left PLAY waiting for one).
        app.refresh_checks()
        settle(app)


def admin_link_check(app, out, tag, problems):
    """ONLINE's Admin pages (the Players card's, on this PC): this PC's server starts with its admin site on its own
    listener, and the link the launcher opens signs its admin in there. The browser is this process, headless: the
    one-time link works from this PC only, and the run has no network."""
    import http.cookiejar
    import urllib.request
    from opendmt3.client import actions
    import importlib.util
    w = app.words
    kept = (app.state.mode, actions.open_link, actions.admin_link)
    opened = []
    web = all(importlib.util.find_spec(m) for m in ("uvicorn", "starlette", "jinja2", "multipart"))
    try:
        app.state.mode = "this_pc"
        app.go("online")
        settle(app)
        keys = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
                and x.words == w("online.admin")]
        if not keys:
            problems.append("%s: no Admin pages on the Players card of ONLINE" % tag)
            return
        actions.open_link = opened.append
        keys[0].press()
        end = time.time() + 30
        while time.time() < end and not opened and app.status_tone != "bad":
            app.root.update()
            time.sleep(0.05)
        settle(app)
        label = "%s_online-admin-%s" % (tag, "opened" if web else "no-site")
        shot(app, out, label)
        measure(app, label, problems)
        if not web:
            # This run's Python has no web libraries (the UI image): no site starts, and the status line says why, in
            # the product's words. The admin site itself is checked where they are (the unit tests, the Wine tests).
            import types
            wanted = w("status.error", error=w.error(types.SimpleNamespace(key="error.admin.no_site")))
            if opened or app.status_tone != "bad" or app.status_text != wanted:
                problems.append("%s: without the web libraries, Admin pages said %r (%s)"
                                % (label, app.status_text, app.status_tone))
            # The page as it is once the admin site has opened (no picture had it): the
            # site's link made up, the rest the launcher's own.
            actions.admin_link = lambda state, host: ("http://127.0.0.1:47000/signin/once/made-up", None)
            keys = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
                    and x.words == w("online.admin")]
            keys[0].press()
            end = time.time() + 10
            while time.time() < end and not opened:
                app.root.update()
                time.sleep(0.05)
            settle(app)
            label = "%s_online-admin-opened" % tag
            shot(app, out, label)
            measure(app, label, problems)
            if not opened or app.status_tone != "ok" or app.status_text != w("online.admin.opened"):
                problems.append("%s: an admin site that opened was said as %r (%s)"
                                % (label, app.status_text, app.status_tone))
            return
        # The first opening makes the player who plays here the server's admin and says so, once (app.open_admin:
        # never a silent change); the pages open either way. This check once took that first word for a failure.
        made = w("online.admin.made", login_id=(app.state.player or "").upper())
        if not opened or app.status_text not in (w("online.admin.opened"), made):
            problems.append("%s: Admin pages opened nothing (%r, %s)" % (label, app.status_text, app.status_tone))
            return
        if app.status_text == made:
            # Said once: the next opening says the pages are open, and opens them again (the key found anew: the
            # page may have been drawn again since).
            first = list(opened)
            keys = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
                    and x.words == w("online.admin")]
            if not keys:
                problems.append("%s: no Admin pages after the first opening" % label)
                return
            keys[0].press()
            end = time.time() + 30
            while time.time() < end and len(opened) == len(first) and app.status_tone != "bad":
                app.root.update()
                time.sleep(0.05)
            settle(app)
            if len(opened) == len(first) or app.status_text != w("online.admin.opened"):
                problems.append("%s: the second opening said %r (%s), not that the pages are open"
                                % (label, app.status_text, app.status_tone))
                return
            opened[:] = opened[len(first):]
        admin = app.host.admin_url
        if not admin or admin == app.host.web_url or not opened[0].startswith(admin + "signin/once/"):
            problems.append("%s: the link %r is not the admin site's one-time sign-in (admin site %r, site %r)"
                            % (label, opened[0], admin, app.host.web_url))
            return
        browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        with browser.open(opened[0], timeout=15) as page:
            where, body = page.geturl(), page.read().decode("utf-8")
        # Signed in on the admin site: its Status page, the admin's name in its header.
        if where != admin + "admin/status" or 'class="who-name"' not in body:
            problems.append("%s: the admin site did not open signed in (%s)" % (label, where))
    finally:
        app.state.mode, actions.open_link, actions.admin_link = kept
        # The server the check started goes, as when the launcher closes: the checks after it start their own.
        app.host.stop()
        app.refresh_checks()
        settle(app)


def lamps_check(app, out, tag, problems):
    """The cabinet's lamps at the column's foot follow who plays at once: the chosen player
    deleted on ONLINE's Players card, ID CARD goes out with the card, not at the next line of the status."""
    from opendmt3.client import dialogs
    w = app.words
    kept = (app.state.mode, app.state.player, dialogs.ask)
    store = app.players()
    try:
        store.create("LAMPY", "pass1234", "DJ LAMPY", who="launcher")
    finally:
        store.db.close()
    try:
        app.state.mode, app.state.player = "this_pc", "LAMPY"
        app.state.save()
        app.go("online")
        settle(app)
        app._paint_status()
        settle(app)
        rows = [x.master for x in widgets_of(app.root) if isinstance(x, widgets.tk.Label) and x.winfo_ismapped()
                and x.cget("text") == "LAMPY"]
        keys = [x for x in widgets_of(rows[0]) if isinstance(x, widgets.Button) and x.words == w("online.remove")] \
            if rows else []
        if not keys:
            problems.append("%s: no Delete for the player LAMPY on ONLINE" % tag)
            return
        # Deleted, the question answered yes.
        dialogs.ask = lambda *a, **k: True
        keys[0].press()
        settle(app)
        shown = {key: getattr(lamp, "lit", None) for key, lamp in app.cabinet_lamps.items()}
        if shown != app.cabinet_lamp_states():
            problems.append("%s: after deleting the player who plays, the lamps show %r where the cabinet has %r"
                            % (tag, shown, app.cabinet_lamp_states()))
        shot(app, out, "%s_online-lamps-after-delete" % tag)
    finally:
        app.state.mode, app.state.player, dialogs.ask = kept
        app.state.save()
        app.refresh_checks()
        settle(app)


def interactions_check(app, out, tag, problems):
    """What the pages do in place, the way a person does it:

    - SCREEN's FPS counter turned on brings its corner's row: only the FRAMES card is made again (the other cards are
      the same widgets), the page stays where it was scrolled to, and the keyboard stays on the switch;
    - a drop-down chosen with the keys (Enter opens it, Down, Enter chooses), the setting saved;
    - ONLINE's Add a player with a password too short: the error under the Password field, nothing in the line under
      the form;
    - RECORDS' week chart: a click on a week, then Left, says each week's number (no pointer resting over a bar)."""
    # ---- SCREEN: one card made again.
    app.go("screen")
    settle(app)
    app.body.canvas.yview_moveto(0.2)
    app.root.update()
    # Where the view starts on the page, in pixels (a fraction of the page's height moves as the page grows).
    top = app.body.canvas.canvasy(0)
    cards_before = [c for c in widgets_of(app.body.inner) if isinstance(c, widgets.Card)]
    switch = [x for x in widgets_of(app.root) if isinstance(x, widgets.Toggle) and x.winfo_ismapped()][1]
    switch.focus_force()
    wait_out(app, 0.1)
    was = app.state.values["show_fps"]
    switch.event_generate("<space>")
    wait_out(app, 0.3)
    cards_after = [c for c in widgets_of(app.body.inner) if isinstance(c, widgets.Card)]
    kept = [c for c in cards_before if c.winfo_exists()]
    shot(app, out, "%s_screen-fps-row" % tag)
    measure(app, "%s_screen-fps-row" % tag, problems)
    if app.state.values["show_fps"] == was:
        problems.append("%s: the FPS counter's switch did not turn" % tag)
    if len(kept) != len(cards_before) - 1 or len(cards_after) != len(cards_before):
        problems.append("%s: turning the FPS counter made %d of the page's %d cards again, not its own one"
                        % (tag, len(cards_before) - len(kept), len(cards_before)))
    if abs(app.body.canvas.canvasy(0) - top) > 2:
        problems.append("%s: the page moved from %d to %d px when a card was made again"
                        % (tag, top, app.body.canvas.canvasy(0)))
    focused = app.root.focus_get()
    if not isinstance(focused, widgets.Toggle):
        problems.append("%s: the keyboard left the switch when its card was made again (on %r)" % (tag, focused))
    # Back as it was, for the screens after this one.
    app.changed("show_fps", was)
    # ---- a drop-down by the keys: the anti-aliasing.
    app.go("screen")
    settle(app)
    select = [x for x in widgets_of(app.root) if isinstance(x, widgets.Select) and x.winfo_viewable()][-1]
    before = select.value
    app.body.show(select, app.ui.px(16))
    select.focus_force()
    wait_out(app, 0.1)
    select.event_generate("<Return>")
    wait_out(app, 0.3)
    if select.list is None:
        problems.append("%s: Enter on a drop-down did not open it" % tag)
    else:
        select.list.canvas.event_generate("<Down>")
        wait_out(app, 0.1)
        select.list.canvas.event_generate("<Return>")
        wait_out(app, 0.3)
        if select.list is not None or select.value == before:
            problems.append("%s: Down and Enter in a drop-down's list did not choose the next one" % tag)
        elif app.state.values["antialiasing"] != select.value:
            problems.append("%s: the drop-down's choice was not kept (%r)" % (tag, app.state.values["antialiasing"]))
    app.changed("antialiasing", before)
    # ---- ONLINE: a form's error under its field.
    kept_mode = app.state.mode
    app.state.mode = "this_pc"
    app.go("online")
    settle(app)
    forms = [x for x in widgets_of(app.root) if isinstance(x, widgets.Form) and "online.dj" in x.fields]
    if forms:
        form = forms[0]
        fields = [form.fields[k] for k in ("online.id", "online.password", "online.dj")]
        fields[0].insert(0, "NEWDJ")
        fields[1].insert(0, "1")
        # Where the fields stand before the error, to hold that an error under one never moves the others.
        places = [f.winfo_rootx() for f in fields] + [form.winfo_width()]
        # Add a player, as a click on it does.
        form.submit_button.press()
        wait_out(app, 0.3)
        shot(app, out, "%s_online-field-error" % tag)
        measure(app, "%s_online-field-error" % tag, problems)
        if [f.winfo_rootx() for f in fields] + [form.winfo_width()] != places:
            problems.append("%s_online-field-error: the error under Password moved the form (%r, then %r)"
                            % (tag, places, [f.winfo_rootx() for f in fields] + [form.winfo_width()]))
        said = [k for k, e in form.errors.items() if e.winfo_ismapped() and e.tone == "bad"]
        if said != ["online.password"] or not fields[1].error:
            problems.append("%s: a password too short was not said under the Password field (%s said)"
                            % (tag, said))
        # Typing in it takes the error back, the line and the edge.
        fields[1].entry.focus_force()
        fields[1].entry.event_generate("<Key>", keysym="a")
        wait_out(app, 0.1)
        if form.errors["online.password"].tone == "bad" or fields[1].error:
            problems.append("%s: typing in the password did not take its error back (its hint again)" % tag)
        # Show takes the keyboard right after the password (Tab from the field), and Space on it shows the words.
        secret = fields[1]
        after = secret.entry.tk_focusNext()
        if after is not secret.toggle:
            problems.append("%s: Tab from the password goes to %r, not its Show" % (tag, after))
        secret.toggle.focus_force()
        wait_out(app, 0.1)
        secret.toggle.event_generate("<space>")
        wait_out(app, 0.1)
        if not secret.shown or secret.entry.cget("show"):
            problems.append("%s: Space on Show did not show the password" % tag)
        # The next stop after Show is the DJ name (the Windows tests type ID, Tab, password, Tab, Tab, DJ name).
        if secret.toggle.tk_focusNext() is not fields[2].entry:
            problems.append("%s: Tab from the password's Show does not go to the DJ name" % tag)
    else:
        problems.append("%s: no add-player form on ONLINE" % tag)
    app.state.mode = kept_mode
    # ---- RECORDS: a week by a click, then by the keys.
    app.go("records")
    settle(app, 10)
    charts = [x for x in widgets_of(app.root) if getattr(x, "opendmt3_weeks", False)]
    if not charts:
        problems.append("%s: no week chart on RECORDS" % tag)
        return
    chart = charts[0]
    app.body.show(chart, app.ui.px(16))
    app.root.update()
    chart.event_generate("<Button-1>", x=chart.winfo_width() - 10, y=chart.winfo_height() // 2)
    wait_out(app, 0.2)
    shot(app, out, "%s_records-week" % tag)
    said = [x.cget("text") for x in widgets_of(app.root) if x.winfo_class() == "Label"]
    clicked = [t for t in said if ": " in t and t.split(": ")[-1].isdigit()]
    # The keyboard on the chart, as the click left it (a generated key goes where the keyboard is).
    chart.focus_force()
    wait_out(app, 0.1)
    chart.event_generate("<Left>")
    wait_out(app, 0.2)
    said_after = [x.cget("text") for x in widgets_of(app.root) if x.winfo_class() == "Label"]
    moved = [t for t in said_after if ": " in t and t.split(": ")[-1].isdigit()]
    if not clicked or not moved or clicked == moved:
        problems.append("%s: a click and Left on the week chart did not say each week (%r, %r)" % (tag, clicked, moved))
    if any("mouse" in t.lower() or "마우스" in t or "point at" in t.lower() for t in said):
        problems.append("%s: the week chart's words ask for a pointer" % tag)


def list_shot(app, shown, out, name):
    """A screenshot of the box round the launcher's window and an open drop-down's list, from the screen itself."""
    SHOTS.append(name)
    faulthandler.dump_traceback_later(STALL, exit=True)
    root = app.root
    left, top = min(root.winfo_rootx(), shown.winfo_rootx()), min(root.winfo_rooty(), shown.winfo_rooty())
    right = max(root.winfo_rootx() + root.winfo_width(), shown.winfo_rootx() + shown.winfo_width())
    bottom = max(root.winfo_rooty() + root.winfo_height(), shown.winfo_rooty() + shown.winfo_height())
    target = os.path.join(out, name + ".png")
    if sys.platform == "win32":
        from PIL import ImageGrab
        ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True).save(target)
        return
    subprocess.run(["import", "-window", "root", "-crop", "%dx%d+%d+%d" % (right - left, bottom - top, left, top),
                    "+repage", target], check=True)


def control_columns(app):
    """Where the setting rows' controls start on the page on show, from the left edge of their row (one place for a
    page whose rows share their names' column)."""
    found = set()
    for row in widgets_of(app.body.inner):
        control = getattr(row, "control", None)
        if hasattr(row, "opendmt3_names") and control is not None and control.winfo_ismapped():
            # The control's visible edge (a switch keeps its ring's room inside its picture).
            found.add(control.winfo_rootx() - row.winfo_rootx() + getattr(control, "opendmt3_inset", 0))
    return sorted(found)


def dropdowns_check(app, out, name, problems):
    """Every drop-down on the page on show opened (widgets.Select): its list whole on the screen, clear of its field
    and over everything at its corners (spacing.check_list); the first one's list shot for a look. Then closed with
    Esc, as a person closes it, and the field shows what it showed before."""
    selects = [w for w in widgets_of(app.root) if isinstance(w, widgets.Select) and w.winfo_viewable()]
    for i, select in enumerate(selects):
        before = select.value
        # Into view first, as a person scrolls to it, then pressed as a person presses it (the pointer's click).
        app.body.show(select, app.ui.px(16))
        app.root.update()
        select.event_generate("<Motion>", x=8, y=8, warp=True)
        select.event_generate("<Button-1>", x=8, y=8)
        app.root.update()
        shown = select.list
        if shown is None:
            problems.append("%s: a drop-down did not open" % name)
            continue
        wait_out(app, 0.3)
        problems.extend(spacing.check_list(shown, app.ui, "%s-list%d" % (name, i + 1), screen_reader()))
        if i == 0:
            # The window and the open list together as the screen shows them (the list is a window of its own, and
            # may reach past the launcher's foot): the screen's pixels round both.
            list_shot(app, shown, out, "%s-list" % name)
        LISTS.append(name)
        shown.canvas.event_generate("<Escape>")
        wait_out(app, 0.15)
        if select.list is not None or select.value != before:
            problems.append("%s: Esc did not close drop-down %d as it was" % (name, i + 1))
    app.body.to_top()
    app.root.update()


def measure(app, name, problems):
    """Text cut off (a label narrower than its text without wrapping), widgets past the window's right edge, and
    content hidden past the window's bottom edge with no way to scroll to it (hidden), and a menu column whose names
    run under its foot (rail_problems)."""
    import tkinter as tk
    root = app.root
    root.update()
    while UNSETTLED:
        # The screen was shot while something was still working: what it shows is not the finished page.
        problems.append("%s: still working when it was shot: %s" % (name, UNSETTLED.pop(0)))
    # Below the visible area with no scroll to bring it up: counted, so a run that looked at nothing says so.
    HIDDEN_LOOKS.append(hidden(app, name, problems))
    rail_problems(app, name, problems)
    # A row of choices cut by its card's edge: a choice that cannot be seen or clicked.
    for row in widgets_of(root):
        if isinstance(row, widgets.Segmented) and row.winfo_ismapped() and \
                row.winfo_width() + 1 < row.opendmt3_picture.width:
            problems.append("%s: a row of choices is cut (%d of %d px shown): %s"
                            % (name, row.winfo_width(), row.opendmt3_picture.width,
                               [words for _, words in row.options]))
    # The boxes, their padding and the gaps between them (spacing.py), counted so a run that measured none says so.
    problems.extend(spacing.check(root, app.ui, name))
    # The composition and the words (compose.py): keys of one role alike, words centred by their ink, the type's
    # steps, headings no smaller than their body, rows on one line, the decoration off the cards' edges.
    problems.extend(compose.check(app, name, screen_reader()))
    SPACED.append(name)
    lit_problems(app, name, problems)
    right = root.winfo_rootx() + root.winfo_width()
    for w in widgets_of(root):
        if not w.winfo_ismapped():
            continue
        cls = w.winfo_class()
        if cls == "Label" and w.cget("text"):
            # Tk shrinks a label when room runs out and cuts its text; the required width says how much it wanted.
            # This holds for wrapping labels too: a wrap width wider than the room left cuts the longest line.
            if w.winfo_reqwidth() > w.winfo_width() + 2:
                problems.append("%s: text cut off: %r (needs %d px, has %d)" % (name, w.cget("text")[:60],
                                                                                w.winfo_reqwidth(), w.winfo_width()))
        if cls in ("Label", "Frame", "Canvas", "TCombobox") and w.winfo_width() > 1:
            if w.winfo_rootx() + w.winfo_width() > right + 1 and w.winfo_viewable():
                # Content inside the scrolled page counts only where it shows.
                problems.append("%s: past the right edge: %s %r" % (name, cls, (w.cget("text") if cls == "Label" else "")[:40]))
        if isinstance(w, tk.Label) and getattr(w, "opendmt3_wrap_set", True) is False and len(w.cget("text")) > 20:
            # Never told its real room: still at its start width (an error in follow_width, or no event).
            problems.append("%s: wrapping never set: %r" % (name, w.cget("text")[:60]))
        if isinstance(w, widgets.Button) and w.winfo_width() + 1 < w.winfo_reqwidth():
            # A button the row has no room for is squeezed and cuts its words.
            problems.append("%s: button squeezed: %r (needs %d px, has %d)" % (name, w.words, w.winfo_reqwidth(),
                                                                              w.winfo_width()))
        if isinstance(w, tk.Label) and wrap_of(w):
            # A wrapping label must still fit its parent's width.
            parent = w.nametowidget(w.winfo_parent())
            if w.winfo_width() > parent.winfo_width() + 2:
                problems.append("%s: wrapped text wider than its box: %r" % (name, w.cget("text")[:60]))


# Every screenshot taken, so the last line counts what was looked at instead of what was meant to be.
SHOTS = []
# A window that never finishes drawing holds update() for good: this long with no new screenshot (the longest stretch
# without one, the resize check, takes about a minute here and three on CI's runners), and the stack of the run says
# where it stood and the size ends, failing, instead of standing silent until the runner's time is up (it once stood
# for 15 minutes at two sizes with not a word of where).
STALL = 300
# Every resize the resize check looked at (resize_check), counted the same way.
RESIZES = []
# The widest window the resize check draws (the virtual screen is 1920 wide), and the events one redraw may handle
# before the window is taken for one that never finishes: a page drawn at a new width handles about a thousand.
RESIZE_TO = 1900
RESIZE_EVENTS = 40000
# What was still working when settle() gave up waiting: the next measure() reports it with its screen.
UNSETTLED = []
# How many widgets each measure() looked at for content hidden with no way to scroll to it (hidden), and the PLAY
# pages held to the launcher's own size (play_fits_check): counted, so a check that met nothing never reads as a pass.
HIDDEN_LOOKS = []
FITS = []
# Every screen whose menu column was measured against its foot (rail_problems), counted the same way.
RAILS = []
# Every screen measured for its boxes and room (spacing.py), for its lit main actions, and every drop-down list opened.
SPACED, LIT_LOOKS, LISTS = [], [], []


def shot(app, out, name, root=None):
    """Screenshot of the launcher window, through the X server (what a person would see)."""
    SHOTS.append(name)
    # The run is moving: the watch for a window that stands still starts again from here.
    faulthandler.dump_traceback_later(STALL, exit=True)
    root = root or app.root
    root.update()
    time.sleep(0.25)
    root.update()
    target = os.path.join(out, name + ".png")
    if sys.platform == "win32":
        # Windows' Tk (tests/e2e/ui/run_wine.sh, at a Windows scaling): the window's area of the screen, as Windows
        # draws it, through Pillow's screen grab (there is no X tool on that side).
        from PIL import ImageGrab
        x, y = root.winfo_rootx(), root.winfo_rooty()
        ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height()), all_screens=True).save(target)
        return target
    wid = root.winfo_id()
    # The Tk frame's parent is the top-level window the window manager would decorate.
    top = root.wm_frame()
    subprocess.run(["import", "-window", top if top and top != "0x0" else str(wid), target], check=True)
    return target


# The launcher's short workers, by the names it gives their threads; each hands its result to the window's pump.
# ("game-server" is not one: it lives as long as the server does.)
WORKERS = {"check": "the ready check", "discs": "the song discs", "find": "the folder search",
           "look": "a path being looked at", "password": "a password being checked", "unpack": "an unpacking",
           "play": "PLAY getting the folder ready", "plays": "the session's plays",
           "lan": "the server for the other PCs", "records": "the records", "connect": "the other server's answer",
           "sign-in": "the sign-in", "updates": "the look for updates", "update": "the update",
           "removing": "putting the game back to remove openDMT3", "song-list": "the song list being saved or sent",
           "server-test": "the connection test"}


def working(app):
    """What the window still waits for, in words ("" when nothing): a worker that has not ended, or a result one
    of them left for the window's pump."""
    busy = sorted({WORKERS[t.name] for t in threading.enumerate() if t.name in WORKERS and t.is_alive()})
    if not app.tasks.empty():
        # A worker has ended, and its result still waits for the window's pump.
        busy.append("a result not drawn yet")
    return ", ".join(busy)


def settle(app, seconds=6.0):
    """Let worker threads (ready check, discs, folder search) finish and their results reach the window.

    Settled means nothing was working over four looks in a row (200 ms, four turns of the window's 50 ms pump):
    a result drawn by the pump may start the next worker. Running out of time is written down for measure(),
    because a screen that is still loading measures as a clean screen."""
    end = time.time() + seconds
    quiet, what = 0, ""
    while time.time() < end:
        app.root.update()
        what = working(app)
        quiet = 0 if what else quiet + 1
        if quiet >= 4:
            break
        time.sleep(0.05)
    else:
        UNSETTLED.append("%s after %g s" % (what or "nothing for long enough", seconds))
    app.root.update()


def button(app, words):
    """The page's button with these words (the way a person finds it)."""
    for w in widgets_of(app.root):
        if isinstance(w, widgets.Button) and w.words == words and w.winfo_ismapped():
            return w
    raise AssertionError("no button %r on the page" % words)


def wait_out(app, seconds):
    """Let the window run (the dialog's rise, a redraw after a resize) for a while."""
    end = time.time() + seconds
    while time.time() < end:
        app.root.update()
        time.sleep(0.02)


def settles(root, most=RESIZE_EVENTS):
    """The window's waiting work done an event at a time, as update() does it: False when it does not run out.

    update() itself never comes back from a window whose widgets keep sizing each other, and the run would stand
    still until its time is up without a word of where."""
    import _tkinter
    # Every kind of event, never waiting for one: what update() asks Tk for.
    flags = _tkinter.ALL_EVENTS | _tkinter.DONT_WAIT
    for _ in range(most):
        if not root.tk.dooneevent(flags):
            return True
    return False


def resize_check(app, out, tag, problems):
    """Every page at every window width, from the narrowest the window takes to a wide monitor's, a pixel at a time
    as a person dragging the window's edge does: a width at which the window never finishes drawing is a problem.

    PLAY's two cards side by side once handed one pixel back and forth through their wrapping labels: at 8 of these
    widths in English and 12 in Korean the window stopped answering (widgets.wrap_width). The three sizes the
    screenshots are taken at missed every one of them."""
    from opendmt3.client.app import NAV
    back = app.root.geometry()
    narrowest, height = app.root.minsize()[0], app.root.winfo_height()
    for page in NAV:
        app.root.geometry("%dx%d+0+0" % (narrowest, height))
        app.go(page)
        settle(app)
        stuck = []
        for width in range(narrowest, RESIZE_TO + 1):
            app.root.geometry("%dx%d+0+0" % (width, height))
            RESIZES.append((page, width))
            # Twice: the first lays the window out at its new width, the second lets what that started come to rest.
            if not (settles(app.root) and settles(app.root)):
                stuck.append(width)
        if stuck:
            problems.append("%s: the %s page never finishes drawing at %d of %d window widths: %s" % (
                tag, page, len(stuck), RESIZE_TO + 1 - narrowest, " ".join(str(width) for width in stuck[:12])))
    # The window as it was, for whatever follows. A window still busy here would hold the run without a word: said,
    # and the run ends with what it found.
    app.root.geometry(back)
    if not (settles(app.root) and settles(app.root)):
        problems.append("%s: the window never finishes drawing once it is back at %s" % (tag, back))
        finish(out, tag, problems)
    app.go(NAV[0])
    settle(app)


def through_dialog(app, out, name, press, answer, problems, extra=None):
    """Press a page button that asks first, as a person would; screenshot and measure the dialog it opens, then
    answer it with `answer(dialog)`. Returns what the dialog answered (None when none opened)."""
    seen = {}

    def look():
        dialog = app.dialog
        if dialog is None:
            problems.append("%s: the button opened no dialog" % name)
            return
        seen["dialog"] = dialog
        # The pointer off the dialog's keys first (a click on an earlier dialog leaves it where this one's main key
        # comes): the shot shows the dialog as it opens, and a hover shot after it differs.
        dialog.canvas.event_generate("<Motion>", x=2, y=2, warp=True)
        wait_out(app, 0.4)
        if dialog.hover is not None:
            problems.append("%s: a key is lit by the pointer with the pointer away from it" % name)
        shot(app, out, name)
        problems.extend("%s: %s" % (name, p) for p in dialog.layout_problems())
        if extra:
            extra(dialog)
        answer(dialog)

    app.root.after(300, look)
    press()
    dialog = seen.get("dialog")
    if dialog is not None and app.dialog is not None:
        problems.append("%s: the dialog stayed after its answer" % name)
    return dialog.result if dialog is not None else None


def click_button(dialog, i):
    """Move the pointer onto a dialog button and click it, through the X server's events."""
    left, top, right, bottom = dialog._boxes[i]
    x, y = dialog.origin[0] + (left + right) // 2, dialog.origin[1] + (top + bottom) // 2
    c = dialog.canvas
    c.event_generate("<Motion>", x=x, y=y, warp=True)
    c.update()
    c.event_generate("<ButtonPress-1>", x=x, y=y)
    c.event_generate("<ButtonRelease-1>", x=x, y=y)


def scroll_check(app, tag, problems, must=True):
    """The page's own scroll bar (widgets.SlimBar) on a page taller than the window: shown, and it pages and drags.
    `must`: the page is taller than the window at every size the run has (SCREEN); otherwise a page that fits the
    window (LAUNCHER at 1600 x 1000, now shot at that size) has no bar to look at."""
    area, bar = app.body.canvas, app.body.bar
    app.body.to_top()
    wait_out(app, 0.1)
    if not must and app.body.head_height + app.body.inner.winfo_reqheight() <= area.winfo_height() + app.ui.px(48):
        # It fits, or nearly: a few pixels to scroll leave no room under the thumb to press for a page.
        return
    if not bar.winfo_ismapped():
        problems.append("%s: no scroll bar on a page taller than the window" % tag)
        return
    # The bar lies over the page's margin: the page keeps the area's whole width while it shows. A bar that took its
    # width from the page laid the page out again each time it came or went, and PLAY at 960 wide came and went with
    # it for good (widgets.ScrollArea._bar_set).
    if area.winfo_width() != app.body.winfo_width():
        problems.append("%s: the scroll bar takes its width from the page (%d of %d)" % (
            tag, area.winfo_width(), app.body.winfo_width()))
    # A press under the thumb turns a page.
    low = bar.winfo_height() - 2
    bar.event_generate("<ButtonPress-1>", x=4, y=low)
    bar.event_generate("<ButtonRelease-1>", x=4, y=low)
    wait_out(app, 0.1)
    if area.yview()[0] <= 0:
        problems.append("%s: a press under the scroll bar's thumb did not turn the page" % tag)
    # A drag that takes the thumb to the trough's top brings the page back to its start.
    top, bottom = bar.thumb()
    hold = int((top + bottom) / 2)
    bar.event_generate("<ButtonPress-1>", x=4, y=hold)
    bar.event_generate("<B1-Motion>", x=4, y=hold - int(top) - 40)
    bar.event_generate("<ButtonRelease-1>", x=4, y=hold - int(top) - 40)
    wait_out(app, 0.1)
    if area.yview()[0] != 0:
        problems.append("%s: dragging the scroll bar's thumb up did not bring the page back (%r)" % (tag, area.yview()))
    if bar.grip is not None:
        problems.append("%s: the scroll bar still holds its thumb after the release" % tag)


def dialogs_check(app, out, tag, problems):
    """The launcher's two questions, opened from their pages, answered by key and by click, at a resize too."""
    from opendmt3.client import dialogs
    app.state.mode = "this_pc"
    app.state.save()
    store = app.players()
    if store.by_login("NOVA") is None:
        store.create("NOVA", "pass1234", "DJ NOVA")
    store.create("LONGNAME", "pass1234", "가나다라마바사아")
    store.db.close()
    app.go("online")
    settle(app)
    # The Remove button on the long name's row (the row holds the name's label).
    # The Delete button on the long name's row (the row holds the name's label).
    remove = [w for w in widgets_of(app.root) if isinstance(w, widgets.Button) and w.words == app.words("online.remove")
              and any(getattr(c, "cget", None) and c.winfo_class() == "Label" and c.cget("text") == "가나다라마바사아"
                      for c in w.master.winfo_children())]
    if len(remove) != 1:
        problems.append("%s: expected the long name's Remove button on Online, found %d" % (tag, len(remove)))
        return
    # Esc keeps the player; the ring starts on Cancel, so Enter alone keeps them too.
    def ring_moves(dialog):
        dialog.canvas.event_generate("<Tab>")
        wait_out(app, 0.1)
        shot(app, out, "%s_dialog-remove-ring" % tag)
        if dialog.focus != 1:
            problems.append("%s: Tab did not move the ring to Remove" % tag)
        dialog.canvas.event_generate("<Shift-Tab>" if sys.platform == "win32" else "<ISO_Left_Tab>")
    answer = through_dialog(app, out, "%s_dialog-remove" % tag, remove[-1].press,
                            lambda d: d.canvas.event_generate("<Escape>"), problems, extra=ring_moves)
    if answer is not False:
        problems.append("%s: Esc on the remove dialog answered %r" % (tag, answer))
    answer = through_dialog(app, out, "%s_dialog-remove-enter" % tag, remove[-1].press,
                            lambda d: d.canvas.event_generate("<Return>"), problems)
    store = app.players()
    kept = store.by_login("LONGNAME") is not None
    store.db.close()
    if answer is not False or not kept:
        problems.append("%s: Enter on the remove dialog removed the player (answer %r)" % (tag, answer))
    # A resize while it is open draws it again for the new size; then the run's own size again, so that every dialog
    # after it is shot at the size this run is about (they were all at 960).
    def resized(dialog):
        back = app.root.geometry()
        app.root.geometry("960x640")
        wait_out(app, 0.6)
        shot(app, out, "%s_dialog-remove-960" % tag)
        problems.extend("%s_dialog-remove-960: %s" % (tag, p) for p in dialog.layout_problems())
        if dialog.size != (app.root.winfo_width(), app.root.winfo_height()):
            problems.append("%s: the dialog was not drawn again after a resize" % tag)
        app.root.geometry(back)
        wait_out(app, 0.6)
        if dialog.size != (app.root.winfo_width(), app.root.winfo_height()):
            problems.append("%s: the dialog was not drawn again for the run's size" % tag)
    answer = through_dialog(app, out, "%s_dialog-remove-click" % tag, remove[-1].press,
                            lambda d: click_button(d, 1), problems, extra=resized)
    store = app.players()
    gone = store.by_login("LONGNAME") is None
    store.db.close()
    if answer is not True or not gone:
        problems.append("%s: clicking Remove did not remove the player (answer %r)" % (tag, answer))
    # The restore question starts on Cancel, so Enter alone changes nothing; the pointer over Put back lights
    # it; clicking it puts the files back.
    app.go("help")
    settle(app)

    def hovered(dialog):
        left, top, right, bottom = dialog._boxes[1]
        dialog.canvas.event_generate("<Motion>", x=dialog.origin[0] + left + 8, y=dialog.origin[1] + top + 8,
                                     warp=True)
        wait_out(app, 0.15)
        shot(app, out, "%s_dialog-restore-hover" % tag)
        # The pointer really over Put back (the shot once equalled the one without it), and the ring still
        # on Cancel, where the question starts.
        if dialog.hover != 1 or dialog.focus != 0:
            problems.append("%s_dialog-restore-hover: the pointer over Put back is %r, the ring on %r"
                            % (tag, dialog.hover, dialog.focus))
    answer = through_dialog(app, out, "%s_dialog-restore" % tag, button(app, app.words("help.restore.confirm")).press,
                            lambda d: d.canvas.event_generate("<Return>"), problems, extra=hovered)
    if answer is not False:
        problems.append("%s: Enter on the restore dialog answered %r, not Cancel" % (tag, answer))
    answer = through_dialog(app, out, "%s_dialog-restore-click" % tag,
                            button(app, app.words("help.restore.confirm")).press, lambda d: click_button(d, 1), problems)
    if answer is not True:
        problems.append("%s: clicking Put back answered %r" % (tag, answer))
    if app.status_tone != "ok":
        problems.append("%s: putting files back did not report (status %r)" % (tag, app.status_text))
    put_back_said = app.status_text
    # What the look for updates says, under the version: nothing newer, then an update with its button.
    from opendmt3.client import updates
    real_check = updates.check
    w = app.words
    for name, result in (("uptodate", updates.Result("uptodate")), ("update", updates.Result("available", "9.9.9"))):
        updates.check = lambda source=None, result=result: result
        try:
            app.go("about")
            settle(app)
            button(app, w("about.check")).press()
            settle(app)
        finally:
            updates.check = real_check
        shot(app, out, "%s_about-%s" % (tag, name))
        measure(app, "%s_about-%s" % (tag, name), problems)
        if app.status_text == put_back_said:
            # Another page: HELP's result left the foot.
            problems.append("%s_about-%s: the foot still says HELP's result %r" % (tag, name, put_back_said))
    # The update's button sits right under the words about it, not at the end of the page.
    said = [x for x in widgets_of(app.root) if x.winfo_class() == "Label" and x.cget("text") == w("about.available", v="9.9.9")]
    press = button(app, w("about.update_now", v="9.9.9"))
    if not said or not 0 <= press.winfo_rooty() - (said[0].winfo_rooty() + said[0].winfo_height()) <= app.ui.px(16):
        problems.append("%s_about-update: the update's button is not under its words" % tag)
    # ...and whole inside the page's visible area, whatever the window's size (the page scrolls to it).
    area = app.body.canvas
    if not (area.winfo_rooty() <= press.winfo_rooty()
            and press.winfo_rooty() + press.winfo_height() <= area.winfo_rooty() + area.winfo_height()):
        problems.append("%s_about-update: the update's button is cut by the page's edge" % tag)
    # Where the page is taller than this window, its scroll bar is there to use (SCREEN's is checked at every size).
    scroll_check(app, tag, problems, must=False)
    # The update under way (client/updating.py opens it while the update is fetched and checked).
    from opendmt3.core import errors
    from opendmt3.client import updating
    app.go("about")
    settle(app)
    shown = updating.Shown(app, "9.9.9")
    dialog = shown.dialog
    wait_out(app, 0.6)
    shot(app, out, "%s_dialog-updating" % tag)
    problems.extend("%s_dialog-updating: %s" % (tag, p) for p in dialog.layout_problems())
    dialog.canvas.event_generate("<Escape>")
    wait_out(app, 0.1)
    if dialog.closed:
        problems.append("%s: Esc closed the update under way" % tag)
    # The same dialog once the whole package is fetched instead of only what changed: its second line says so.
    shown.told("whole")
    wait_out(app, 0.3)
    shot(app, out, "%s_dialog-updating-whole" % tag)
    problems.extend("%s_dialog-updating-whole: %s" % (tag, p) for p in dialog.layout_problems())
    if dialog.detail != w("about.updating.whole"):
        problems.append("%s: the update's dialog does not say the whole update is downloading" % tag)
    shown.close()
    if not dialog.closed or app.dialog is not None:
        problems.append("%s: the update's dialog stayed open" % tag)
    # An update that is not put in, told as updating.run tells it: one that is not signed, one not downloaded.
    for name, key in (("unsigned", "error.update.unsigned"), ("download", "error.update.download")):
        error = updates.UpdateError(errors.TEXT[key][0].format(version="9.9.9"), key, version="9.9.9")
        # The product's own words for it (updating.failure), in the dialog dialogs.tell would open.
        title, heading, detail = updating.failure(w, errors.say(error, app.state.language))
        told = dialogs.Dialog(app.root, app.ui, "error", title, heading, detail,
                              [(w("common.ok"), True, dialogs.KINDS["error"]["button"])], default=0, cancel=True)
        wait_out(app, 0.6)
        shot(app, out, "%s_dialog-update-%s" % (tag, name))
        problems.extend("%s_dialog-update-%s: %s" % (tag, name, p) for p in told.layout_problems())
        told.close(True)
    return dialogs


def repair_check(app, out, tag, problems):
    """Repair on Help (pages/help.py, client/repair.py), each way it can end: the work under way, nothing to
    repair, files put back (with the launcher's own among them, or not), some not put back, a package that cannot be
    read, and a launcher run from a plain folder. The repair itself is a stand-in that answers each of them in turn:
    run from source there is no installed package to compare with."""
    import threading
    from opendmt3.client import repair
    w = app.words
    app.go("help")
    settle(app)
    row = button(app, w("help.repair")).master
    app.body.show(row, app.ui.px(14))
    wait_out(app, 0.2)
    shot(app, out, "%s_help-repair" % tag)
    measure(app, "%s_help-repair" % tag, problems)
    current = os.path.join("current", "openDMT3.exe")
    outcomes = [
        ("fine", repair.Result(812, [], [], [])),
        ("done", repair.Result(812, ["Update.exe"], [], [])),
        ("restart", repair.Result(812, [], [current], [])),
        ("partly", repair.Result(812, [], [current, "Update.exe"], [current])),
        ("failed", repair.RepairError("the installed package cannot be read (run the openDMT3 installer again and "
                                      "choose Repair)", "error.repair.package")),
        ("source", repair.RepairError("repair works in the launcher installed by the openDMT3 installer",
                                      "error.repair.not_installed")),
    ]
    real = repair.run
    # The launcher's own files put back: its one key starts it again; here the start is only noted.
    restarted, real_restart = [], app.restart
    app.restart = lambda: restarted.append(True)
    try:
        for i, (name, outcome) in enumerate(outcomes):
            go, seen = threading.Event(), {}

            def stand_in(root=None, outcome=outcome, go=go):
                # Held until the work under way has been looked at.
                go.wait(10)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

            repair.run = stand_in
            button(app, w("help.repair")).press()
            working = app.dialog
            if working is None:
                problems.append("%s: Repair opened no dialog" % tag)
                continue
            if i == 0:
                wait_out(app, 0.4)
                shot(app, out, "%s_dialog-repair-working" % tag)
                problems.extend("%s_dialog-repair-working: %s" % (tag, p) for p in working.layout_problems())
            label = "%s_dialog-repair-%s" % (tag, name)

            def look(label=label, working=working, seen=seen, tries=[0]):
                # The answer is a dialog of its own once the work is done; it waits for its Enter.
                dialog = app.dialog
                if dialog is None or dialog is working:
                    tries[0] += 1
                    if tries[0] < 100:
                        app.root.after(100, look)
                    return
                seen["dialog"] = dialog
                wait_out(app, 0.4)
                shot(app, out, label)
                problems.extend("%s: %s" % (label, p) for p in dialog.layout_problems())
                dialog.canvas.event_generate("<Return>")

            app.root.after(200, look)
            go.set()
            end = time.time() + 12
            while "dialog" not in seen and time.time() < end:
                wait_out(app, 0.1)
            wait_out(app, 0.3)
            if "dialog" not in seen:
                problems.append("%s: Repair said nothing when it ended" % label)
            elif app.dialog is not None:
                problems.append("%s: the dialog stayed after its answer" % label)
    finally:
        repair.run = real
        app.restart = real_restart
        if restarted != [True]:
            problems.append("%s: a repair of the launcher's own files did not start it again once (%r)"
                            % (tag, restarted))


def remove_check(app, out, tag, made, problems):
    """Uninstall on Help (pages/help.py, client/leaving.py), as a person goes through it.

    Run from source there is nothing to uninstall, and a running game stops it: both are said. Then, with an
    uninstaller made to look present: the question for a game folder that is gone; the question with its two ways on
    after Cancel (the ring starts on Cancel, Esc and Enter there keep everything, Tab moves the ring); and Remove all,
    through the progress dialog and the last step to the hand-over. The hand-over is caught: the window stays and
    Velopack's uninstall is never started here.
    """
    from opendmt3.client import leaving
    from opendmt3.client.pages import help as help_page
    w = app.words
    app.go("help")
    settle(app)
    # The row itself, brought into view as a person scrolls to it.
    row = button(app, w("help.uninstall")).master
    app.body.show(row, app.ui.px(14))
    wait_out(app, 0.2)
    shot(app, out, "%s_help-uninstall" % tag)
    measure(app, "%s_help-uninstall" % tag, problems)

    def uninstall():
        button(app, w("help.uninstall")).press()

    def enter(dialog):
        dialog.canvas.event_generate("<Return>")

    def escape(dialog):
        dialog.canvas.event_generate("<Escape>")

    through_dialog(app, out, "%s_dialog-uninstall-source" % tag, uninstall, enter, problems)
    app.busy = True
    try:
        through_dialog(app, out, "%s_dialog-uninstall-busy" % tag, uninstall, enter, problems)
    finally:
        app.busy = False
    real = (leaving.uninstaller, leaving.start_uninstall, leaving.before_uninstall, app.close)
    started, closed, gate = [], [], threading.Event()
    leaving.uninstaller = lambda: "C:\\Users\\player\\AppData\\Local\\openDMT3\\Update.exe"
    leaving.start_uninstall = lambda updater, everything=False, **kw: started.append((updater, everything))

    def held(state):
        # The progress dialog stays up until it has been shot and measured.
        gate.wait(10)
        return real[2](state)

    def close():
        # The window's own close would end this test: the dialog goes, the window stays.
        closed.append(True)
        if app.dialog is not None:
            app.dialog.close(None)
            app.dialog = None

    leaving.before_uninstall, app.close = held, close
    try:
        folder = app.state.game_folder
        app.state.game_folder = os.path.join(os.path.dirname(folder), "moved away")
        through_dialog(app, out, "%s_dialog-uninstall-gone" % tag, uninstall, escape, problems)

        def names_the_game(named):
            """The question says the game's files go back only when there are some to put back."""
            def look(dialog):
                if (w("help.uninstall.game") in (dialog.detail or "")) != named:
                    problems.append("%s: the uninstall question %s the game's files: %r"
                                    % (tag, "does not name" if named else "names", dialog.detail))
            return look

        # A folder an older openDMT3 changed: its files go back, and the question says so.
        app.state.game_folder = made["played"]
        through_dialog(app, out, "%s_dialog-uninstall-changed" % tag, uninstall, escape, problems,
                       extra=names_the_game(True))
        app.state.game_folder = folder

        def keys(dialog):
            # Cancel, Remove, Remove all: the ring starts on Cancel.
            if dialog.focus != 0 or [b[1] for b in dialog.buttons] != [None, "keep", "all"]:
                problems.append("%s: the uninstall question is not Cancel, Remove, Remove all from Cancel" % tag)
            dialog.canvas.event_generate("<Tab>")
            wait_out(app, 0.1)
            if dialog.focus != 1:
                problems.append("%s: Tab did not move the ring to Remove" % tag)
            dialog.canvas.event_generate("<Shift-Tab>" if sys.platform == "win32" else "<ISO_Left_Tab>")
            wait_out(app, 0.1)
            # The folder PLAY alone used has nothing to put back: the question says nothing of the game's files.
            names_the_game(False)(dialog)
        answer = through_dialog(app, out, "%s_dialog-uninstall" % tag, uninstall, escape, problems, extra=keys)
        if answer is not None or started or closed or app.then is not None:
            problems.append("%s: Esc on the uninstall question did something (answer %r)" % (tag, answer))
        answer = through_dialog(app, out, "%s_dialog-uninstall-enter" % tag, uninstall, enter, problems)
        if answer is not None or started or closed:
            problems.append("%s: Enter on the uninstall question did something (answer %r)" % (tag, answer))

        # Remove all, clicked as a person would.
        def yes():
            dialog = app.dialog
            if dialog is None:
                problems.append("%s: Uninstall opened no question" % tag)
                return
            wait_out(app, 0.3)
            click_button(dialog, 2)
        app.root.after(300, yes)
        uninstall()
        progress = app.dialog
        if progress is None or not progress.progress:
            problems.append("%s: no progress dialog while the game's files go back" % tag)
        else:
            wait_out(app, 0.4)
            name = "%s_dialog-uninstall-removing" % tag
            shot(app, out, name)
            problems.extend("%s: %s" % (name, p) for p in progress.layout_problems())
            # Closing the window now (its X, Alt+F4) waits: the game's files are going back.
            type(app).close(app)
            wait_out(app, 0.1)
            if progress.closed or not app.root.winfo_exists():
                problems.append("%s: closing the window stopped putting the game's files back" % tag)
        gate.set()
        settle(app)
        # The last step: one word in the launcher's own dialog (Velopack's window never shows), then the hand-over.
        last = app.dialog
        if last is None or not last.progress or closed:
            problems.append("%s: no last step in the launcher's own dialog before it closed" % tag)
        else:
            wait_out(app, 0.4)
            name = "%s_dialog-uninstall-done" % tag
            shot(app, out, name)
            problems.extend("%s: %s" % (name, p) for p in last.layout_problems())
        wait_out(app, help_page.LAST_STEP_MS / 1000.0 + 0.4)
        if not closed or app.then is None:
            problems.append("%s: the window did not hand over to the uninstall (closed %r)" % (tag, closed))
        else:
            app.then()
            if started != [(leaving.uninstaller(), True)]:
                problems.append("%s: the uninstall was not started with Remove all: %r" % (tag, started))
    finally:
        gate.set()
        leaving.uninstaller, leaving.start_uninstall, leaving.before_uninstall, app.close = real
        app.then = None


def damaged_database_check(app, out, tag, problems):
    """This PC's database damaged: PLAY and Online say so where the players are listed, with the button to its
    folder, and the window goes on (it once failed to start at all)."""
    real = app.host.path
    damaged = os.path.join(os.path.dirname(real), "damaged", "openDMT3.sqlite")
    os.makedirs(os.path.dirname(damaged), exist_ok=True)
    with open(damaged, "wb") as f:
        f.write(b"not a database " * 512)
    app.host.path, mode = damaged, app.state.mode
    app.state.mode = "this_pc"
    try:
        for page in ("play", "online"):
            app.go(page)
            settle(app)
            name = "%s_%s-damaged-database" % (tag, page)
            shot(app, out, name)
            measure(app, name, problems)
            try:
                button(app, app.words("db.broken.open"))
            except AssertionError:
                problems.append("%s: no word of the damaged database where the players are listed" % name)
            # PLAY waits, and the foot says so in the check's pink.
            if app.ready() or app.status_tone != "bad":
                problems.append("%s: with the database damaged PLAY is %s and the foot says %r (%s)"
                                % (name, "lit" if app.ready() else "off", app.status_text, app.status_tone))
    finally:
        app.host.path, app.state.mode = real, mode
        # The check made again with the database back, as the launcher makes it at its next start.
        app.refresh_checks()
        settle(app)


def help_links_check(app, out, tag, problems):
    """HELP's lines lead to the setting they name: each link, right after its sentence,
    opens SCREEN with that setting's row in view and the keyboard on its control."""
    w = app.words
    for link_key, setting_key in (("help.crash.1.go", "screen.mode"), ("help.crash.2.go", "screen.videos")):
        app.go("help")
        settle(app)
        links = [x for x in widgets_of(app.root) if x.winfo_class() == "Label" and x.winfo_ismapped()
                 and x.cget("text") == w(link_key) + " \u203a"]
        if not links:
            problems.append("%s_help: no link %r" % (tag, w(link_key)))
            continue
        # Clicked, as a person follows it (a key goes to the window with the keyboard, not to the link).
        links[0].event_generate("<Button-1>")
        settle(app)
        rows = [x for x in widgets_of(app.body.inner) if w(setting_key) in getattr(x, "opendmt3_names", ())]
        focused = app.root.focus_get()
        area = app.body.canvas
        if app.page != "screen" or not rows or focused is not getattr(rows[0], "control", None):
            problems.append("%s_help: %r led to %s, the keyboard on %r" % (tag, w(link_key), app.page, focused))
        elif not (area.winfo_rooty() <= rows[0].winfo_rooty()
                  and rows[0].winfo_rooty() + rows[0].winfo_height() <= area.winfo_rooty() + area.winfo_height()):
            problems.append("%s_help: %r led to a row out of sight" % (tag, w(link_key)))
    shot(app, out, "%s_help-link-videos" % tag)
    measure(app, "%s_help-link-videos" % tag, problems)


def failed_action_check(app, out, tag, problems):
    """A click whose error nothing caught: said in the launcher's own dialog, naming the key that started it, and the
    window goes on."""
    w = app.words
    app.go("help")
    settle(app)
    key = button(app, w("help.report.save"))
    kept = key.command

    def made_up():
        raise RuntimeError("a made-up failure inside a click")

    key.command = made_up
    # The launcher's own handler for this click (the run's own counts every other uncaught error as a problem).
    run_handler, app.root.report_callback_exception = app.root.report_callback_exception, app._callback_failed
    seen = {}

    def press():
        # As Tk runs a click: the error goes to the window's report_callback_exception, whose dialog waits in it.
        app.root.after(0, key.press)
        wait_out(app, 2.5)

    def answer(dialog):
        seen["message"] = dialog.message
        dialog.canvas.event_generate("<Return>")

    try:
        through_dialog(app, out, "%s_dialog-action-failed" % tag, press, answer, problems)
    finally:
        key.command = kept
        app.root.report_callback_exception = run_handler
    if seen.get("message") != w("crash.action.named", action=w("help.report.save").rstrip(".…").strip()):
        problems.append("%s_dialog-action-failed: the failure was said as %r, not by its key"
                        % (tag, seen.get("message")))
    if not app.root.winfo_exists():
        problems.append("%s: the window did not go on after a failed action" % tag)


def song_list_check(app, out, tag, problems):
    """The Game page's song list for a server, as a person uses it: Save the song list... opens the launcher's own Save
    dialog with the path on the desktop chosen whole (typing replaces it), the file is made from the made-up game
    folder while a dialog of work under way shows, and the saved one is said with its size; Send the song list to
    this server shows only to a server's admin, and with no network here its failure is said in the launcher's own
    dialog too. Every dialog is measured like the pages."""
    import tempfile
    from opendmt3.client import dialogs
    from opendmt3.server.services import songlist
    w = app.words
    app.state.mode = "this_pc"
    app.refresh_checks()
    app.go("game")
    settle(app)
    if any(isinstance(x, widgets.Button) and x.words == w("game.songlist.send") for x in widgets_of(app.root)):
        problems.append("%s: Send the song list shows without a server's admin signed in" % tag)
    target = os.path.join(tempfile.mkdtemp(), "saved-song-list.zip")
    seen = {}

    def path_dialog():
        dialog = app.dialog
        if not isinstance(dialog, dialogs.PathDialog):
            problems.append("%s: Save the song list... opened no Save dialog" % tag)
            return
        wait_out(app, 0.4)
        shot(app, out, "%s_dialog-save-song-list" % tag)
        problems.extend("%s_dialog-save-song-list: %s" % (tag, p) for p in dialog.layout_problems())
        seen["start"] = dialog.entry.get()
        seen["chosen"] = (app.root.focus_get() in (dialog.entry, getattr(dialog.entry, "entry", None))
                          and dialog.entry.selection_present())
        if dialog.ring:
            # One keyboard mark on the screen: the path's box has it, so no button wears the ring.
            problems.append("%s_dialog-save-song-list: two keyboard rings, the path's box and a button" % tag)
        # Typing replaces the whole path, as it was chosen.
        dialog.entry.delete(0, "end")
        dialog.entry.insert(0, target)
        wait_out(app, 0.1)
        shot(app, out, "%s_dialog-save-song-list-typed" % tag)
        dialog.entry.event_generate("<Return>")

    def answered(name, key, tries=200):
        """The dialog that ends the work (one button: it says how it ended), shot and measured once it shows, then
        answered with Enter; the dialog of work under way before it shot once. Each look schedules the next before it
        runs the window (a shot does): the dialog that ends the work opens its own wait inside whatever runs the window
        when the work ends, and the next look, already scheduled, answers it there."""
        gate.clear()

        def look(left=tries):
            dialog = app.dialog
            final = dialog is not None and not dialog.progress and len(dialog.buttons) == 1
            if not final:
                if left:
                    app.root.after(100, lambda: look(left - 1))
                else:
                    problems.append("%s: no dialog said how %s ended" % (tag, name))
                if dialog is not None and dialog.progress and name + "-working" not in seen:
                    seen[name + "-working"] = True
                    wait_out(app, 0.4)
                    shot(app, out, "%s_dialog-%s-working" % (tag, name))
                    if dialog.closed:
                        # The work is held until this shot: a closed dialog here is a shot of the page instead.
                        problems.append("%s_dialog-%s-working: the work's dialog closed before it was shot"
                                        % (tag, name))
                    else:
                        problems.extend("%s_dialog-%s-working: %s" % (tag, name, p) for p in dialog.layout_problems())
                    gate.set()
                return
            if key in seen:
                # Answered already, by a look that ran inside this one's shot.
                return
            seen[key] = dialog.message
            wait_out(app, 0.4)
            if dialog.closed:
                return
            shot(app, out, "%s_dialog-%s" % (tag, name))
            problems.extend("%s_dialog-%s: %s" % (tag, name, p) for p in dialog.layout_problems())
            dialog.canvas.event_generate("<Return>")
        app.root.after(200, look)

    # The work itself held until the dialog of work under way is shot (the shot once showed the page after it closed).
    from opendmt3.client import actions
    gate = threading.Event()
    real_work = (actions.save_song_list, actions.send_song_list)

    def held(work):
        def run(*a, **kw):
            gate.wait(10)
            return work(*a, **kw)
        return run

    actions.save_song_list, actions.send_song_list = held(real_work[0]), held(real_work[1])
    app.root.after(300, path_dialog)
    answered("song-list-saved", "saved")
    button(app, w("game.songlist.save")).press()
    settle(app, 30)
    if seen.get("start", "").rsplit(os.sep, 1)[-1] != songlist.NAME or not seen.get("chosen"):
        problems.append("%s: the Save dialog did not start on the desktop's %s, chosen whole: %r" % (tag, songlist.NAME, seen))
    try:
        held = songlist.look(target)["songs"]
    except Exception as e:  # noqa: BLE001  (said as a problem of this check)
        held = "not saved: %s" % e
    if held != 8 or seen.get("saved") != w("songlist.saved", songs=8):
        problems.append("%s: the song list saved holds %r songs, said %r" % (tag, held, seen.get("saved")))
    # Signed in as another server's admin: Send shows; with no network here the send fails, said in a dialog.
    app.state.mode, app.state.server_url = "server", "http://192.168.0.10:4730"
    app.state.remote = {"game": "192.168.0.10:4725", "version": "0.3.0", "login_id": "BOSS", "dj_name": "BOSS",
                        "card": "2" * 20, "token": "t", "is_admin": True}
    app.refresh_checks()
    app.go("game")
    settle(app)

    def ask_send():
        dialog = app.dialog
        if dialog is None:
            problems.append("%s: Send the song list asked nothing first" % tag)
            return
        wait_out(app, 0.4)
        shot(app, out, "%s_dialog-send-song-list" % tag)
        problems.extend("%s_dialog-send-song-list: %s" % (tag, p) for p in dialog.layout_problems())
        # A question that replaces something starts on Cancel: its own key is clicked.
        click_button(dialog, 1)

    app.root.after(300, ask_send)
    answered("song-list-not-sent", "not_sent")
    button(app, w("game.songlist.send")).press()
    settle(app, 30)
    if seen.get("not_sent") != w("songlist.not_sent"):
        problems.append("%s: a send that could not reach the server was said as %r" % (tag, seen.get("not_sent")))
    actions.save_song_list, actions.send_song_list = real_work
    app.state.mode, app.state.remote = "this_pc", None
    app.refresh_checks()


def stopped_check(out, tag, lang, problems):
    """The windows of their own the launcher shows when its window is not there: an error nothing caught
    (main._stopped, installer.run), and PLAY from the desktop shortcut that cannot go (main._play_failed)."""
    from opendmt3.client import dialogs, i18n
    w = i18n.Words(lang)
    for name, args in (
            ("launcher-stopped", (w("crash.title"), w("crash.message"),
                                  w("crash.detail", error="A made-up error that stopped the launcher at start.",
                                    path="C:\\Users\\player\\AppData\\Roaming\\openDMT3\\logs\\launcher.log"),
                                  [(w("crash.logs"), "logs", "neutral"), (w("common.close"), "close", "info")])),
            # As main._play_failed makes it: what is so, why (the line that stops PLAY, in its own words), and the way
            # into the launcher.
            ("play-blocked", (w("quick.failed.title"), w("quick.failed"),
                              "%s\n%s" % (w.error(g.GameError(
                                  "no client data (the game's PC client and its files) at or below "
                                  "D:\\Games\\TECHNIKA 3 (moved)", "error.game.no_folder",
                                  path="D:\\Games\\TECHNIKA 3 (moved)")), w("quick.failed.detail")),
                              [(w("common.close"), "close", "neutral"), (w("quick.failed.open"), "open", "info")])),
            ("installer-stopped", (w("crash.title"), w("crash.message"),
                                   w("crash.detail", error="A made-up error that stopped the installer.",
                                     path="C:\\Users\\player\\AppData\\Local\\Temp\\openDMT3-setup.log"),
                                   [(w("common.close"), "close", "info")]))):
        # The kind each one has in the product: the ready check's stop is a warning, the others errors.
        kind = "warn" if name == "play-blocked" else "error"
        root, dialog = dialogs.window(kind, *args, default=len(args[3]) - 1, cancel="close", language=lang)
        end = time.time() + 1.0
        while time.time() < end:
            root.update()
            time.sleep(0.02)

        class Holder:
            pass
        holder = Holder()
        holder.root = root
        shot(holder, out, "%s_%s" % (tag, name), root=root)
        problems.extend("%s_%s: %s" % (tag, name, p) for p in dialog.layout_problems())
        keys = getattr(root, "opendmt3_keys", None)
        if name == "installer-stopped" and keys:
            # Esc with the keyboard on the header's close key does what it does in the dialog.
            keys[-1].focus_force()
            root.update()
            keys[-1].event_generate("<Escape>")
        else:
            dialog.canvas.event_generate("<Escape>")
        root.update()
        if not dialog.closed:
            problems.append("%s: Esc did not close the %s window" % (tag, name))


def standalone_check(out, tag, lang, problems):
    """The window the launcher shows when it cannot read its settings (main._cannot_start), in the language
    Windows is shown in (here the run's own)."""
    from opendmt3.client import dialogs, i18n
    w = i18n.Words(lang)
    root, dialog = dialogs.window("error", w("start.title"), w("start.broken"),
                                  w("start.broken.detail",
                                    path="C:\\Users\\player\\AppData\\Roaming\\openDMT3\\launcher.json"),
                                  # As main._cannot_start has it: Start over in the main action's blue.
                                  [(w("common.close"), "close", "neutral"), (w("start.over"), "reset", "info")],
                                  default=1, cancel="close", language=lang)
    end = time.time() + 1.0
    while time.time() < end:
        root.update()
        time.sleep(0.02)

    class Holder:
        pass
    holder = Holder()
    holder.root = root
    shot(holder, out, "%s_cannot-start" % tag, root=root)
    problems.extend("%s_cannot-start: %s" % (tag, p) for p in dialog.layout_problems())
    dialog.canvas.event_generate("<Escape>")
    root.update()
    # The answer starts as "close" (the cancel value): only a closed dialog proves Esc answered it.
    if not dialog.closed or dialog.result != "close":
        problems.append("%s: Esc did not answer the start-up dialog (closed %r, answer %r)"
                        % (tag, dialog.closed, dialog.result))


def installer_check(out, tag, problems):
    """The installer's dialogs (opendmt3/client/installer.py) around a stand-in for Velopack's setup: every question, the
    work under way, the end, and a failure. Velopack itself runs in the Wine tests (tests/e2e/windows)."""
    from opendmt3 import __version__
    from opendmt3.client import installer
    home = tempfile.mkdtemp()
    os.environ["LOCALAPPDATA"] = home
    app = os.path.join(home, "openDMT3")
    os.makedirs(os.path.join(app, "current"))
    # The installed launcher's stub: here a script that only leaves a mark that it ran.
    stub = os.path.join(app, "openDMT3.exe")
    if sys.platform == "win32":
        # Windows starts only a real program under that name: the mark is left where the stub would be started.
        installer.start_launcher = lambda: open(os.path.join(home, "started"), "w").close()
    else:
        with open(stub, "w") as f:
            f.write("#!/bin/sh\ntouch '%s/started'\n" % home)
        os.chmod(stub, 0o755)

    def fake_setup(code, version):
        """A stand-in for Velopack's setup that takes a second, then installs `version` or fails."""
        if sys.platform == "win32":
            # Windows runs a .cmd by that name; it hands its arguments to this Python, which does the same work.
            helper = os.path.join(home, "setup-%d.py" % code)
            with open(helper, "w") as f:
                f.write("import sys, time\ntime.sleep(1)\n")
                if code == 0:
                    f.write("open(%r, 'w').write('<version>%s</version>')\n" % (os.path.join(app, "current", "sq.version"),
                                                                               version))
                else:
                    f.write("open(sys.argv[3], 'a').write('[12:00:01] [ERROR] Not enough space on the disk.\\n')\n")
                f.write("sys.exit(%d)\n" % code)
            path = os.path.join(home, "setup-%d.cmd" % code)
            with open(path, "w") as f:
                f.write('@"%s" "%s" %%*\r\n@exit /b %%errorlevel%%\r\n' % (sys.executable, helper))
            os.environ["OPENDMT3_VELOPACK_SETUP"] = path
            return
        path = os.path.join(home, "setup-%d.sh" % code)
        with open(path, "w") as f:
            f.write("#!/bin/sh\nsleep 1\n")
            if code == 0:
                f.write("printf '<version>%s</version>' > '%s/current/sq.version'\n" % (version, app))
            else:
                f.write("echo '[12:00:01] [ERROR] Not enough space on the disk.' >> \"$3\"\n")
            f.write("exit %d\n" % code)
        os.chmod(path, 0o755)
        os.environ["OPENDMT3_VELOPACK_SETUP"] = path

    def installed(version):
        sq = os.path.join(app, "current", "sq.version")
        if version is None:
            if os.path.exists(sq):
                os.remove(sq)
        else:
            with open(sq, "w") as f:
                f.write("<version>%s</version>" % version)

    def run_until(inst, seconds, until=lambda: False):
        end = time.time() + seconds
        while time.time() < end and not until():
            try:
                inst.root.update()
            except Exception:  # noqa: BLE001  (the window closed itself)
                return
            time.sleep(0.02)

    class Shot:
        def __init__(self, root):
            self.root = root

    # The question each case asks (installer.plan's words), so a case whose versions no longer make its state is
    # said, not shot as another case under its name.
    questions = {"fresh": ("setup.install.ask", {"v": __version__}), "update": ("setup.update.ask", {"v": __version__}),
                 "same": ("setup.installed", {"v": __version__}), "newer": ("setup.back.ask", {})}
    # The version the update finds installed: the one just before this one (0.4.1: 0.4.0, 0.5.0: 0.4.0, 1.0.0:
    # 0.0.0), made from this version so it stays older as the launcher's version grows (a fixed 0.4.1 made the update
    # the newer case until 0.4.1 and the same case at it).
    major, minor, patch = installer.version_key(__version__)[0]
    older = ("%d.%d.%d" % (major, minor, patch - 1) if patch else "%d.%d.0" % (major, minor - 1) if minor
             else "%d.0.0" % (major - 1))
    for name, have, running in (("fresh", None, False), ("update", older, True), ("same", __version__, False),
                                ("newer", "9.0.0", False)):
        installed(have)
        installer.launcher_open = lambda running=running: running
        inst = installer.Installer()
        run_until(inst, 0.6)
        shot(Shot(inst.root), out, "%s_setup-%s" % (tag, name), root=inst.root)
        problems.extend("%s_setup-%s: %s" % (tag, name, p) for p in inst.dialog.layout_problems())
        # The case's own question, in the installer's language (the words the dialog was given).
        key, values = questions[name]
        if inst.dialog.message != inst.words(key, **values):
            problems.append("%s_setup-%s: the installer asks %r, not this case's question"
                            % (tag, name, inst.dialog.message))
        inst.dialog.canvas.event_generate("<Escape>")
        run_until(inst, 0.3)
    # This version installed: Uninstall beside Repair and Open, then the launcher's HELP choices (Cancel first, Keep
    # data, Remove all), the work under way and the last word. Velopack's uninstall is a stand-in here that takes a
    # second and takes the installed version away (the Wine test remove.sh runs the real one).
    from opendmt3.client import leaving
    asked_for = []

    def fake_uninstall(updater, everything=False, popen=None):
        asked_for.append((updater, everything))
        script = "import os, time; time.sleep(1); os.remove(%r)" % os.path.join(app, "current", "sq.version")
        return subprocess.Popen([sys.executable, "-c", script])

    real_uninstall, leaving.start_uninstall = leaving.start_uninstall, fake_uninstall
    try:
        installed(__version__)
        installer.launcher_open = lambda: False
        inst = installer.Installer()
        run_until(inst, 0.5)
        offered = [b[1] for b in inst.dialog.buttons]
        if offered != ["uninstall", "repair", "open"]:
            problems.append("%s: this version installed offers %r, not Uninstall, Repair and Open" % (tag, offered))
        inst.dialog.close("uninstall")
        run_until(inst, 0.5)
        shot(Shot(inst.root), out, "%s_setup-uninstall-ask" % tag, root=inst.root)
        problems.extend("%s_setup-uninstall-ask: %s" % (tag, p) for p in inst.dialog.layout_problems())
        choices_offered = [b[1] for b in inst.dialog.buttons]
        if choices_offered != ["cancel", "keep", "all"]:
            problems.append("%s: the installer's Uninstall offers %r, not Cancel, Remove and Remove all"
                            % (tag, choices_offered))
        inst.dialog.close("keep")
        run_until(inst, 0.5)
        shot(Shot(inst.root), out, "%s_setup-uninstalling" % tag, root=inst.root)
        run_until(inst, 4.0, until=lambda: inst.dialog.message == inst.words("setup.uninstalled"))
        run_until(inst, 0.3)
        shot(Shot(inst.root), out, "%s_setup-uninstalled" % tag, root=inst.root)
        problems.extend("%s_setup-uninstalled: %s" % (tag, p) for p in inst.dialog.layout_problems())
        if inst.dialog.message != inst.words("setup.uninstalled") or installer.installed_version() is not None:
            problems.append("%s: the installer's Uninstall did not end uninstalled: %r" % (tag, inst.dialog.message))
        if asked_for != [(os.path.join(app, "Update.exe"), False)]:
            problems.append("%s: the installer's Remove started %r" % (tag, asked_for))
        inst.root.destroy()
    finally:
        leaving.start_uninstall = real_uninstall
    # Install from nothing, with an installer a server's site handed out (preset.py): the question says which
    # server it is set up for; then the work under way, the end, the launcher started, and the server left for it.
    from opendmt3.core import preset
    from opendmt3.client import state as launcher_state
    handed = os.path.join(home, "openDMT3-win-Setup.exe")
    with open(handed, "wb") as f:
        f.write(b"MZ stand-in" + preset.tail("http://192.168.0.10:4730", "192.168.0.10:4730"))
    os.environ["OPENDMT3_SETUP_FILE"] = handed
    installed(None)
    fake_setup(0, __version__)
    inst = installer.Installer()
    run_until(inst, 0.5)
    shot(Shot(inst.root), out, "%s_setup-from-a-server" % tag, root=inst.root)
    problems.extend("%s_setup-from-a-server: %s" % (tag, p) for p in inst.dialog.layout_problems())
    if inst.words("setup.for", name="192.168.0.10:4730") not in (inst.dialog.detail or ""):
        problems.append("%s: the installer did not say the server it is set up for: %r" % (tag, inst.dialog.detail))
    inst.dialog.canvas.event_generate("<Return>")
    run_until(inst, 0.5)
    shot(Shot(inst.root), out, "%s_setup-working" % tag, root=inst.root)
    problems.extend("%s_setup-working: %s" % (tag, p) for p in inst.dialog.layout_problems())
    inst.dialog.canvas.event_generate("<Escape>")
    run_until(inst, 1.2, until=lambda: inst.process.poll() is not None)
    run_until(inst, 0.4)
    shot(Shot(inst.root), out, "%s_setup-done" % tag, root=inst.root)
    run_until(inst, 2.0)
    if not os.path.exists(os.path.join(home, "started")):
        problems.append("%s: the installer did not start the launcher" % tag)
    if installer.installed_version() != __version__:
        problems.append("%s: the stand-in setup did not install" % tag)
    if not os.path.isfile(os.path.join(launcher_state.config_dir(), preset.FILE_NAME)):
        problems.append("%s: the installer did not leave its server for the launcher" % tag)
    os.environ.pop("OPENDMT3_SETUP_FILE", None)
    preset.take(launcher_state.config_dir())
    # A failure: Velopack's last error line and where the log is.
    installed(None)
    fake_setup(1, __version__)
    inst = installer.Installer()
    run_until(inst, 0.5)
    inst.dialog.canvas.event_generate("<Return>")
    run_until(inst, 2.5, until=lambda: inst.process is not None and inst.process.poll() is not None)
    run_until(inst, 0.6)
    shot(Shot(inst.root), out, "%s_setup-failed" % tag, root=inst.root)
    problems.extend("%s_setup-failed: %s" % (tag, p) for p in inst.dialog.layout_problems())
    # Velopack's known cause in the person's own words, never its English line under Korean.
    if inst.words("setup.cause.space") not in (inst.dialog.detail or "") or \
            (inst.words.language == "ko" and "Not enough space" in (inst.dialog.detail or "")):
        problems.append("%s: the failure did not say Velopack's cause in its words: %r" % (tag, inst.dialog.detail))
    inst.root.destroy()
    # Velopack's setup missing (an antivirus took it): a failure with no log to open, and Close works.
    os.environ["OPENDMT3_VELOPACK_SETUP"] = os.path.join(home, "missing.exe")
    inst = installer.Installer()
    run_until(inst, 0.5)
    inst.dialog.canvas.event_generate("<Return>")
    run_until(inst, 0.6)
    shot(Shot(inst.root), out, "%s_setup-missing" % tag, root=inst.root)
    words = [b[1] for b in inst.dialog.buttons]
    if words != ["close"]:
        problems.append("%s: a failure without a log offers %r" % (tag, words))
    inst.dialog.canvas.event_generate("<Return>")
    run_until(inst, 0.3)
    # A game running on this PC: the installer waits instead of closing the launcher and its server (here before the
    # update from the version before this one).
    installed(older)
    installer.game_running = lambda: True
    inst = installer.Installer()
    run_until(inst, 0.5)
    shot(Shot(inst.root), out, "%s_setup-game-running" % tag, root=inst.root)
    problems.extend("%s_setup-game-running: %s" % (tag, p) for p in inst.dialog.layout_problems())
    if inst.dialog.message != inst.words("setup.game"):
        problems.append("%s: the installer did not wait for the game: %r" % (tag, inst.dialog.message))
    inst.root.destroy()


# ------------------------------------------------------------------------------- taking the game in

# Where the made-up game folders and archives are, by the names EXPECTED gives them: the home folder's Desktop and
# Downloads on Linux, the ones Windows names on Windows (main() sets them).
PLACES = {}
# What each path made up for the search must read as on its card: (where it is, below its place; its state).
EXPECTED = (
    ("Desktop/TECHNIKA 3/unpacked/game", "ready"),
    ("Desktop/Unfinished copy/game", "not_here"),
    ("Desktop/Venue cabinet/game", "not_here"),
    ("Desktop/Version modified/game", "ready"),
    ("Desktop/Was played before/game", "ready"),
    ("Desktop/Without charts/game", "not_here"),
    ("Desktop/Without previews/game", "ready"),
    ("Desktop/Without tutorial/game", "not_here"),
    ("Desktop/Without videos/game", "ready"),
    ("Downloads/technika3-copy.7z", "unpack"),
    ("Downloads/technika3-zip.zip", "unpack"),
    ("Downloads/technika3-parts.7z.001", "unpack"),
    ("Downloads/djmax-locked.7z", "unpack"),
    ("Downloads/dmt3-wrapped.zip", "unpack"),
    ("Downloads/parts/technika3-gap.7z.001", "not_here"),
    ("Downloads/technika3-broken.7z", "not_here"),
)


def card_of(app, path):
    """The card of a path on the page (client/cards.py), the way a person finds it."""
    from opendmt3.client import cards
    for w in widgets_of(app.root):
        if isinstance(w, cards.Card) and os.path.normcase(w.found.path) == os.path.normcase(path) and w.winfo_ismapped():
            return w
    raise AssertionError("no card for %s" % path)


def button_in(widget, words):
    """The button with these words inside one card."""
    for w in widgets_of(widget):
        if isinstance(w, widgets.Button) and w.words == words:
            return w
    raise AssertionError("no button %r in the card" % words)


def placed(rel):
    """The real path of a made-up path EXPECTED names ("Desktop/...", "Downloads/...")."""
    first, *rest = rel.split("/")
    return os.path.join(PLACES[first], *rest)


def unplaced(path):
    """A path the search found, said as EXPECTED says it (below its place), or whole when it is in none of them."""
    for name, base in PLACES.items():
        inside = os.path.relpath(path, base) if os.path.splitdrive(path)[0] == os.path.splitdrive(base)[0] else ".."
        if not inside.startswith(".."):
            return "/".join([name] + inside.split(os.sep))
    return path


def disc_check(app, out, tag, made, problems):
    """DISC CHECK after the search: every form made up above is on the list with the state it must have, the best
    folder is the one in use, and the list is shot from its top to its end."""
    guide = app.guide
    items = {os.path.normcase(f.path): f for f in guide.found.items or []}
    for rel, state in EXPECTED:
        path = os.path.normcase(placed(rel))
        found = items.get(path)
        if found is None:
            problems.append("%s: DISC CHECK did not list %s" % (tag, rel))
        elif found.state != state:
            problems.append("%s: %s reads %s, not %s (%s)" % (tag, rel, found.state, state,
                                                             found.sentence(app.words)))
    if len(items) != len(EXPECTED):
        problems.append("%s: DISC CHECK lists %d paths, %d were made" % (tag, len(items), len(EXPECTED)))
    if os.path.normcase(made["own"]) in items:
        problems.append("%s: DISC CHECK lists openDMT3's own portable zip (%s)"
                        % (tag, items[os.path.normcase(made["own"])].sentence(app.words)))
    for found in items.values():
        if found.kind == "archive" and found.songs is not None:
            # An archive the search found is said from its listing alone: counting its songs took files out of it.
            problems.append("%s: %s was found and its songs counted" % (tag, unplaced(found.path)))
    # The best folder is the one in use: one that plays with the original PC client (not the modified one).
    using = items.get(os.path.normcase(app.state.game_folder or ""))
    if using is None or using.state != "ready" or using.client != "original":
        problems.append("%s: the folder in use is %r, not one with the original PC client" % (tag, app.state.game_folder))
    # The rest of the screens are made with the first folder.
    app.set_folder(made["root"])
    guide.found.paint()
    settle(app)
    # The list from its top to its end, a screen at a time.
    area = guide.body.canvas
    for i, at in enumerate((0.0, 0.5, 1.0)):
        area.yview_moveto(at)
        wait_out(app, 0.15)
        name = "%s_guide2-list%d" % (tag, i + 1)
        shot(app, out, name)
        measure(app, name, problems)
    guide.body.to_top()
    # Every card's state in its own words: what --inspect says too.
    with open(os.path.join(out, "lines-%s.txt" % tag), "w", encoding="utf-8") as f:
        for found in guide.found.items or []:
            f.write("%-9s %s\n          %s\n" % (found.state, unplaced(found.path), found.sentence(app.words)))


def drive(app, out, tag, start, steps, problems, seconds=40):
    """Press `start` and answer the dialogs it opens one after another, as a person would. steps are (shot name, the
    dialog's message, answer(dialog), optional): each new dialog is matched to the next step with its message, shot
    and measured, then answered. An optional step may pass unseen (a check over before it could be shot)."""
    state = {"i": 0, "seen": None, "tries": 0}

    def poll():
        if state["i"] >= len(steps):
            return
        dialog = app.dialog
        if dialog is None or dialog is state["seen"] or dialog.closed:
            state["tries"] += 1
            if state["tries"] < seconds * 20:
                app.root.after(50, poll)
            else:
                problems.append("%s: no dialog came for %s" % (tag, steps[state["i"]][0]))
            return
        state["seen"], state["tries"] = dialog, 0
        j = state["i"]
        # Optional steps the dialogs went past: only those may be skipped.
        while j < len(steps) and steps[j][1] != dialog.message and steps[j][3]:
            j += 1
        if j >= len(steps) or steps[j][1] != dialog.message:
            problems.append("%s: %s expected, a dialog saying %r came" % (tag, steps[state["i"]][0], dialog.message))
            state["i"] = len(steps)
            dialog.close(dialog.cancel_value)
            return
        name, _, answer, optional = steps[j]
        state["i"] = j + 1
        wait_out(app, 0.5)
        if dialog.closed:
            # Over before it could be shot (a quick check): only an optional step may pass so.
            if not optional:
                problems.append("%s: %s closed before it could be shot" % (tag, name))
            app.root.after(50, poll)
            return
        shot(app, out, "%s_%s" % (tag, name))
        if dialog.closed:
            # Over while it was shot (a quick check ends by itself, as a password's did under Wine): its drawing is
            # gone, so there is nothing to measure or answer, and only an optional step may end so. Measuring it
            # anyway raised in this timer and the steps after it were never answered: the run stood still.
            if not optional:
                problems.append("%s: %s closed while it was shot" % (tag, name))
            app.root.after(50, poll)
            return
        problems.extend("%s_%s: %s" % (tag, name, p) for p in dialog.layout_problems())
        answer(dialog)
        app.root.after(50, poll)

    app.root.after(100, poll)
    start()
    missing = [step[0] for step in steps[state["i"]:] if not step[3]]
    if missing:
        problems.append("%s: the dialogs ended before %s" % (tag, ", ".join(missing)))


def type_in(dialog, words):
    """Type into a dialog's field (a password) and press its main button with Enter."""
    field = dialog.entry()
    field.delete(0, "end")
    field.insert(0, words)
    field.event_generate("<Return>")


def unpack_check(app, out, tag, made, problems):
    """Unpack... from the cards, as a person goes through it: where it goes and the room; the work under way (held,
    to be shot) with Stop asked and Keep unpacking; the end; a password asked, a password that does not open the
    archive, the right one; an unpacking that fails; and a real one, whose game folder is listed ready and used."""
    import threading
    from opendmt3.client import intake, unpack
    w = app.words
    guide = app.guide
    enter = lambda d: d.canvas.event_generate("<Return>")  # noqa: E731  (an answer, as short as the step it is)
    escape = lambda d: d.canvas.event_generate("<Escape>")  # noqa: E731
    real = unpack.Unpacking
    gate = threading.Event()

    class Held:
        """The work stood in for: it says how far it is, then waits until the shots are taken."""

        def __init__(self, archive, parent, password=None, progress=None, cancel=None):
            self.progress, self.cancel = progress, cancel

        def run(self):
            self.progress(0.42, 260)
            gate.wait(30)
            if self.cancel.is_set():
                raise unpack.Stopped()
            return made["root"]

    def keep(dialog):
        # Keep unpacking: the work goes on under a new progress dialog.
        click_button(dialog, 0)

    def end_work(dialog):
        # The work ends (its gate opens) and its dialog closes by itself.
        gate.set()

    asked, working, done = w("unpack.ask"), w("unpack.working"), w("unpack.done")
    try:
        unpack.Unpacking = Held
        drive(app, out, tag, button_in(card_of(app, made["archive"]), w("intake.unpack")).press, [
            ("unpack-ask", asked, enter, False),
            ("unpack-working", working, lambda d: click_button(d, 0), False),
            ("unpack-stop", w("unpack.stop.ask"), keep, False),
            ("unpack-working-again", working, end_work, False),
            ("unpack-done", done, enter, False),
        ], problems)
        gate.clear()
        settle(app, 10)

        class Fails(Held):
            def run(self):
                raise intake.said("error.source.damaged")

        unpack.Unpacking = Fails
        drive(app, out, tag, button_in(card_of(app, made["archive"]), w("intake.unpack")).press, [
            ("unpack-ask-again", asked, enter, False),
            ("unpack-failed", w("unpack.failed"), enter, False),
        ], problems)
    finally:
        unpack.Unpacking = real
    settle(app, 10)
    # The password: asked first, said when it does not open the archive, then the room asked as for any archive.
    locked, checking = w.error(intake.said("error.source.password")), w("unpack.checking")
    def kept_inside(dialog):
        """Tab and Shift+Tab go round inside the dialog: never to the page under it, whose keys would change it with
        the dialog still up."""
        page = app.page
        dialog.entry().entry.focus_force()
        app.root.update()
        for key in ("<Tab>",) * 6 + ("<Shift-Tab>",) * 6:
            app.root.focus_get().event_generate(key)
            app.root.update()
            at = app.root.focus_get()
            if at is None or not str(at).startswith(str(dialog.canvas)):
                problems.append("%s: %s took the keyboard out of the password dialog, to %s" % (tag, key, at))
                break
        if app.page != page:
            problems.append("%s: the page under the password dialog changed (%s)" % (tag, app.page))

    drive(app, out, tag, button_in(card_of(app, made["locked"]), w("intake.unpack")).press, [
        ("unpack-password", locked, lambda d: (kept_inside(d), type_in(d, "not-it")), False),
        ("unpack-password-checking", checking, lambda d: None, True),
        ("unpack-password-again", locked, lambda d: type_in(d, "made-up-1"), False),
        ("unpack-password-checking-again", checking, lambda d: None, True),
        ("unpack-ask-unlocked", asked, escape, False),
    ], problems, seconds=60)
    settle(app, 10)
    # A real unpacking, through the official 7-Zip: the new game folder is listed ready, and used.
    drive(app, out, tag, button_in(card_of(app, made["archive"]), w("intake.unpack")).press, [
        ("unpack-ask-real", asked, enter, False),
        ("unpack-working-real", working, lambda d: None, True),
        ("unpack-done-real", done, enter, False),
    ], problems, seconds=60)
    settle(app, 20)
    unpacked = os.path.join(os.path.dirname(made["archive"]), "technika3-copy")
    found = next((f for f in app.guide.found.items or [] if os.path.normcase(f.path) == os.path.normcase(unpacked)
                  or os.path.normcase(f.root or "") == os.path.normcase(os.path.join(unpacked, "TECHNIKA 3"))), None)
    if found is None or found.state != intake.READY:
        problems.append("%s: the unpacked game folder is not listed ready (%r)" % (tag, found and found.state))
    elif os.path.normcase(app.state.game_folder or "") != os.path.normcase(found.root):
        problems.append("%s: the unpacked game folder is not the one in use" % tag)
    leftovers = [n for n in os.listdir(os.path.dirname(made["archive"])) if n.startswith(unpack.WORK_PREFIX)]
    if leftovers:
        problems.append("%s: the unpacking left %s behind" % (tag, leftovers))
    guide.body.to_top()
    settle(app)
    shot(app, out, "%s_guide2-unpacked" % tag)
    measure(app, "%s_guide2-unpacked" % tag, problems)
    # Back to the folder the rest of the screens are made with.
    app.set_folder(made["root"])
    guide.found.paint()
    settle(app)


def game_page_check(app, out, tag, problems):
    """The Game page's card: the folder in use, the list Change... opens under it, and no folder chosen yet."""
    from opendmt3.client import find
    w = app.words
    app.go("game")
    settle(app, 10)
    button(app, w("game.change")).press()
    settle(app, 40)
    for name, at in (("game-change", 0.0), ("game-change-end", 1.0)):
        app.body.canvas.yview_moveto(at)
        wait_out(app, 0.15)
        shot(app, out, "%s_%s" % (tag, name))
        measure(app, "%s_%s" % (tag, name), problems)
    button(app, w("game.change")).press()
    settle(app)
    # No folder chosen, and none found: the card says so, and the list under it says where to choose one.
    kept, paths = app.state.game_folder, find.paths
    find.paths = lambda where=None, depth=None, cancel=None: iter(())
    try:
        app.state.game_folder = None
        app.folder_look = None
        # As the launcher does when the folder changes: the ready check made again, so the status line and PLAY are
        # those of this state (the shot once showed "Ready to play" and PLAY lit over "no game folder chosen").
        app.refresh_checks()
        app.go("game")
        settle(app, 10)
        shot(app, out, "%s_game-none" % tag)
        measure(app, "%s_game-none" % tag, problems)
        if app.status_text != w("status.choose_folder.here") or app.ready():
            problems.append("%s_game-none: with no folder the status says %r and PLAY is %s"
                            % (tag, app.status_text, "lit" if app.ready() else "off"))
    finally:
        find.paths = paths
        if app.game_list is not None:
            app.game_list.stop()
        app.game_list = None
        app.state.game_folder = kept
        app.folder_look = None
    app.refresh_checks()
    app.go("game")
    settle(app, 10)


def songs_row_check(app, label, why, key, problems):
    """The Screen page's Songs row as it stands: its words those of `why` with the main screen's facts, and the key to
    Windows' display settings there only when `key` (pressed: the address it would open, never opened)."""
    from opendmt3.client import actions, window_room
    from opendmt3.client.pages import settings as settings_page
    v = app.state.values
    songs = window_room.songs_rate(window_room.main_screen(), v["frame_pacing"], v["motion_clarity"], v["vsync"],
                                   (app.state.last_session or {}).get("songs"))
    facts = {k: window_room.hz_words(songs[k]) for k in ("hz", "now", "highest", "signal") if k in songs}
    said = app.words("screen.songs." + why, **facts)
    if songs["why"] != why or said not in labels(app):
        problems.append("%s: the Songs row says %r, not %r" % (label, songs["why"], why))
    keys = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
            and x.words == app.words("screen.songs.settings")]
    if bool(keys) != key:
        problems.append("%s: the Songs row has %d keys to Windows' display settings" % (label, len(keys)))
    if keys:
        # Pressed as a person presses it: the address it opens, taken here, never handed to Windows.
        kept, opened = actions.open_link, []
        actions.open_link = opened.append
        try:
            keys[0].press()
            app.root.update()
        finally:
            actions.open_link = kept
        if opened != [settings_page.DISPLAY_SETTINGS]:
            problems.append("%s: the display settings key opened %r" % (label, opened))


def songs_states_check(app, out, tag, problems, smallest=False):
    """The Screen page's Songs row in the states a player meets it in, each shot and measured: a 240 Hz screen (its own
    rate, nothing to do), a 144 Hz monitor set to 60 Hz (60, and the key), the CRT beam on a 240 Hz screen (60 for it),
    the game's own frame pacing, and the last game's note of a version of the game the layer left at 60; with
    `smallest`, each again at the smallest size the window takes, the row in view there too."""
    from opendmt3.client import window_room
    main, last = window_room.main_screen, app.state.last_session
    kept = {name: app.state.values[name] for name in ("frame_pacing", "motion_clarity", "display_mode")}

    def screen(now, highest, signal):
        return {"name": "DISPLAY1", "main": True, "size": (1920, 1080), "current": now, "highest": highest,
                "signal": signal, "signal_exact": None,
                "advice": window_room.refresh_advice(now, highest, signal)}

    states = (("240", screen(240, 240, 240), {}, None, "screen", False),
              ("set-lower", screen(60, 144, 60), {}, None, "set_lower", True),
              ("motion", screen(240, 240, 240), {"motion_clarity": "crt"}, None, "motion", False),
              ("pacing", screen(240, 240, 240), {"frame_pacing": "game"}, None, "pacing", False),
              ("build", screen(240, 240, 240), {}, {"hz": 60, "why": "build", "line": "every state at 60"}, "build",
               False))
    try:
        for name, scr, values, note, why, key in states:
            window_room.main_screen = lambda scr=scr: scr
            for value_name, value in dict(kept, **values).items():
                app.state.values[value_name] = value
            app.state.last_session = dict(last or {}, songs=note)
            app.go("screen")
            settle(app)
            label = "%s_screen-songs-%s" % (tag, name)

            def in_view():
                """The row in view: the page scrolled to it as a person scrolls (the Frames card under Display)."""
                row = [x for x in widgets_of(app.root) if x.winfo_class() == "Label" and x.winfo_ismapped()
                       and x.cget("text") == app.words("screen.songs")]
                if row:
                    app.body.show(row[0], app.ui.px(16))
                    settle(app)

            in_view()
            shot(app, out, label)
            measure(app, label, problems)
            songs_row_check(app, label, why, key, problems)
            if smallest:
                # The smallest window a person can drag it to: the row's words wrap in the room the key leaves.
                back = app.root.geometry()
                app.root.geometry("%dx%d+0+0" % tuple(app.root.minsize()))
                settle(app)
                in_view()
                shot(app, out, label + "-smallest")
                measure(app, label + "-smallest", problems)
                songs_row_check(app, label + "-smallest", why, key, problems)
                app.root.geometry(back)
                settle(app)
    finally:
        window_room.main_screen = main
        app.state.last_session = last
        for value_name, value in kept.items():
            app.state.values[value_name] = value
        app.state.save()


def labels(app):
    """The words of every label and button showing on the page, as a person reads them."""
    return [x.cget("text") for x in widgets_of(app.root)
            if x.winfo_class() == "Label" and x.winfo_ismapped() and x.cget("text")] + [
        x.words for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped() and x.words]


def play_states_check(app, out, tag, made, problems):
    """The Play page in the states a first walk through the launcher meets and the pages' own run never showed: no
    folder chosen, the cabinet's client, a copy without the file with the tutorial (the game would stop), a copy whose
    song list was cut short, a modified PC client, a guest and a player on this PC, offline, and another server with
    nobody signed in. Each is shot and measured, and held to what the page must say there: why PLAY cannot go, under
    the line that stops it and on the status line (in the player's language), the way to the page that fixes it by
    that page's name, and the How to play line of who plays."""
    w = app.words
    desktop = os.path.dirname(os.path.dirname(os.path.dirname(made["root"])))
    kept = (app.state.game_folder, app.state.mode, app.state.player, app.state.server_url, app.state.remote)

    def show(name, folder, mode="this_pc", player="NOVA", remote=None):
        app.state.game_folder, app.state.mode, app.state.player = folder, mode, player
        app.state.server_url, app.state.remote = ("http://192.168.0.10:4730", remote) if mode == "server" else (None, None)
        app.discs = None
        app.refresh_checks()
        app.go("play")
        settle(app, 10)
        shot(app, out, "%s_play-%s" % (tag, name))
        measure(app, "%s_play-%s" % (tag, name), problems)
        return labels(app)

    def held(name, said, *wanted, ready=False, status=None, absent=(), tone=None):
        """Each of `wanted` is a label on the page, none of `absent` is; PLAY is lit or not; the status line and its
        tone."""
        if tone is not None and app.status_tone != tone:
            problems.append("%s_play-%s: the status line's tone is %r, not %r" % (tag, name, app.status_tone, tone))
        for words in wanted:
            if words not in said:
                problems.append("%s_play-%s: the page does not say %r" % (tag, name, words))
        for words in absent:
            if words in said:
                problems.append("%s_play-%s: the page says %r" % (tag, name, words))
        if app.ready() != ready:
            problems.append("%s_play-%s: PLAY is %s" % (tag, name, "lit" if app.ready() else "off"))
        if status is not None and app.status_text != status:
            problems.append("%s_play-%s: the status line says %r, not %r" % (tag, name, app.status_text, status))

    try:
        # No folder chosen yet: the line's own reason, the way to the Game page by its name, the status line.
        said = show("no-folder", None)
        held("no-folder", said, w.error(g.GameError("no client data chosen yet", "error.game.not_chosen")),
             w("play.go.game") + " \u203a", status=w("status.choose_folder"))
        # The cabinet's client: the card's own sentence under the line and on the status line; the link leads to the
        # Game page, where another folder is chosen (it once led to Help, which said the same list again).
        cabinet = w.error(g.GameError("The cabinet's client: does not work here, the PC client is needed.",
                                      "error.game.cabinet_client"))
        said = show("cabinet", os.path.join(desktop, "Venue cabinet", "game"))
        # The foot says it short and in the check's pink: the sentence is on the card above.
        held("cabinet", said, cabinet, w("play.go.game") + " \u203a", status=w("status.fix_check"), tone="bad")
        # A copy without the file with the tutorial: what the game would do, and the one thing to do.
        said = show("no-tutorial", os.path.join(desktop, "Without tutorial", "game"))
        held("no-tutorial", said, w("intake.line.no_tutorial"), w("play.go.game") + " \u203a",
             status=w("status.fix_check"), tone="bad")
        # A copy whose song list was cut short while it was copied: said with its reason, never a bare line.
        said = show("damaged", os.path.join(desktop, "Unfinished copy", "game"))
        held("damaged", said, w("play.go.game") + " \u203a")
        if app.status_text not in said:
            # The status line's reason is the one under the line that stops PLAY.
            problems.append("%s_play-damaged: the page does not say why PLAY cannot go (%r)" % (tag, app.status_text))
        # A modified PC client plays: the note of what it plays without, under its line.
        said = show("modified", os.path.join(desktop, "Version modified", "game"))
        held("modified", said, w("intake.line.modified"), ready=True)
        # A player's card goes in; a guest plays with NO ID CARD, and nothing is recorded. No card of instructions on
        # PLAY (how the game plays is the docs' guides'): none of its old lines anywhere.
        said = show("player", made["root"])
        held("player", said, w("play.who.hint"), w("play.records"), ready=True, absent=(w("play.who.hint.guest"),))
        said = show("guest", made["root"], player=None)
        held("guest", said, w("play.who.hint.guest"), ready=True, absent=(w("play.who.hint"), w("play.records")))
        # Offline: everyone a guest, and where that is changed (ONLINE, one press away).
        said = show("offline", made["root"], mode="offline", player=None)
        held("offline", said, w("play.offline"), "ONLINE \u203a", ready=True)
        # Another server, connected, nobody signed in: nothing is broken, the status line says to sign in.
        said = show("server-signed-out", made["root"], mode="server", player=None,
                    remote={"game": "192.168.0.10:4725", "version": "0.3.0"})
        held("server-signed-out", said, w("play.who.signin"), w("check.remote"), w("play.go.online") + " \u203a",
             status=w("status.sign_in_first"))
        # A guest has no records: the RECORDS page says so, with the way to the PLAY page where a player is chosen,
        # named as the menu names it (the link HELP's lines have too).
        app.state.game_folder, app.state.mode, app.state.player = made["root"], "this_pc", None
        app.state.server_url, app.state.remote = None, None
        app.go("records")
        settle(app, 10)
        shot(app, out, "%s_records-guest" % tag)
        measure(app, "%s_records-guest" % tag, problems)
        from opendmt3.client import pages
        if pages.TITLES["play"] + " \u203a" not in labels(app):
            problems.append("%s_records-guest: no way to the PLAY page for a guest" % tag)
    finally:
        app.state.game_folder, app.state.mode, app.state.player, app.state.server_url, app.state.remote = kept
        app.discs = None
        app.refresh_checks()
        app.load_discs()
        app.go("play")
        settle(app, 10)


# The longest kind of title a session lists: it wraps over lines in a narrow card.
LONG_TITLE = "An Extremely Long Made-up Song Title That Wraps Over Lines (Extended Mix)"


def play_fits_check(app, out, tag, problems):
    """PLAY, the page the launcher opens on, shows whole at the size the launcher opens at (app._size_window: 1180x760
    at 100 %, never more than 92 % of the screen), in the states a player meets there: no session yet, after a
    session of three cleared stages (the most the page lists) with long titles, and after a crash.

    After such a session the page ran 147 to 276 px under 0.3.0's bottom bar with Windows' fonts (100 to 200 %), and
    152 to 170 in this Linux run: it scrolled, but a player saw My records cut by the bar and nothing under it. Where the
    screen leaves the window less than the launcher's full size (150 % on a 1080-line screen), the page may scroll
    there: shot and measured as every page is, not held to fit."""
    back = app.root.geometry()
    kept = (app.state.mode, app.state.player, app.state.last_session)
    # The window as the launcher opens it on this screen, and the launcher's full size at this scale.
    app._size_window()
    settle(app)
    size = (app.root.winfo_width(), app.root.winfo_height())
    whole = size[0] >= app.ui.px(1180) and size[1] >= app.ui.px(760)
    # A long title beside the result screen's widest words; a CLUB set; and one an older launcher kept, its score alone.
    plays = [{"title": LONG_TITLE, "pattern": 3, "score": 299654, "mode_name": "STAR", "rank": "S++", "combo": 1204,
              "trophy": "perfect_play"},
             {"title": "가나다라마바사아자차카타파하", "pattern": 0, "score": 1164530, "mode_name": "CLUB", "rank": "A+",
              "combo": 820, "trophy": "all_combo"},
             {"title": "Made-up Song 7", "pattern": 2, "score": 301220}]
    sessions = (("no-session", None),
                ("three-plays", {"seconds": 754, "exit_code": 0, "dumps": 0, "crashed": False, "plays": plays}),
                ("crashed", {"seconds": 42, "exit_code": -1073741819, "dumps": 1, "crashed": True, "plays": []}))
    try:
        # A player of this PC: the page shows the most for one (their records' button with its line).
        app.state.mode, app.state.player = "this_pc", "NOVA"
        for name, session in sessions:
            app.state.last_session = session
            app.go("play")
            settle(app)
            label = "%s_play-fits-%s" % (tag, name)
            shot(app, out, label)
            measure(app, label, problems)
            # The page's height past the area that shows it, once what was just drawn is laid out.
            app.root.update_idletasks()
            over = app.body.inner.winfo_height() - app.body.canvas.winfo_height()
            if whole:
                FITS.append(label)
                if over > 1:
                    problems.append("%s: PLAY does not show whole at the launcher's own size %dx%d: %d px under "
                                    "the window's foot" % (label, size[0], size[1], over))
    finally:
        app.state.mode, app.state.player, app.state.last_session = kept
        app.root.geometry(back)
        settle(app)


def at_smallest(app, out, name, problems):
    """The screen on show again at the smallest size the window takes (its minsize, which a person dragging its edge
    stops at): shot and measured there, then the window back at the size it had."""
    back = app.root.geometry()
    app.root.geometry("%dx%d+0+0" % tuple(app.root.minsize()))
    settle(app)
    shot(app, out, name + "-smallest")
    measure(app, name + "-smallest", problems)
    app.root.geometry(back)
    settle(app)


def planted_composition_check(app, out, tag, problems):
    """compose.py tried on pages made up to fail it, at this run's own fonts and scale, before it is trusted with the
    real ones: a key two pixels short, a key whose words stand three pixels low, a key stretched across its card, a
    label in a size that is none of the type's steps, a setting whose control stands off its name's line, a slider too
    short to set a value by, a card off the page's left edge, and the stage's colour in the gap beside a card; then, on
    a short page, a card for one key and its line, and three cards across the whole column one under another (said
    where the column is wide enough for two side by side); then two cards side by side that end apart and a key flush
    in a card's cut corner. Each must be said; the run's own page must be said of nothing."""
    import tkinter as tk
    from opendmt3.client import theme
    app.go("controls")
    settle(app)
    clean = compose.check(app, "%s_controls" % tag, screen_reader())
    if clean:
        problems.append("%s: the composition check says of a page as it is: %s" % (tag, clean[0]))
    content = app.body.inner.winfo_children()[0]
    for child in content.winfo_children():
        child.destroy()
    made = widgets.Card(content, app.ui, title="Made-up group")
    made.pack(fill="x")
    short = widgets.Button(made.body, app.ui, "Short key", lambda: None)
    short.pack(anchor="w")
    short.configure(height=short.winfo_reqheight() - app.ui.px(2))
    low = widgets.Button(made.body, app.ui, "Low words", lambda: None)
    low.pack(anchor="w", pady=(app.ui.px(8), 0))
    low.move(low.label, 0, app.ui.px(3))
    across = widgets.Button(made.body, app.ui, "Across", lambda: None, fill=True)
    across.pack(fill="x", pady=(app.ui.px(8), 0))
    tk.Label(made.body, text="Made-up words in seven points", font=("Pretendard", 7), bg=theme.PANEL,
             fg=theme.TEXT).pack(anchor="w")
    row = widgets.setting_row(made.body, app.ui, "Made-up setting",
                              lambda p: widgets.Slider(p, app.ui, 50, lambda v: None, width=120))
    row.pack(fill="x")
    row.control.grid_configure(pady=(app.ui.px(12), 0))
    off = widgets.Card(content, app.ui, title="Made-up offside")
    off.pack(fill="x", padx=(app.ui.px(10), 0), pady=(app.ui.px(16), 0))
    tk.Label(off.body, text="A card off the page's left edge", font=app.fonts.body, bg=theme.PANEL,
             fg=theme.TEXT).pack(anchor="w")
    # The stage's blue in the gap at the first card's left, where the page's own colour must be (in the page's own
    # area, round the content, where the content's children could not reach).
    shard = tk.Frame(app.body.inner, bg=theme.BLUE, width=app.ui.px(6), height=app.ui.px(40))
    shard.place(in_=made, x=-app.ui.px(6), rely=0.5, anchor="w")
    settle(app)
    shot(app, out, "%s_planted-composition" % tag)
    said = compose.check(app, "%s_planted-composition" % tag, screen_reader())
    wanted = (("Short key", "tall"), ("Low words", "off the key's middle"), ("Across", "stretched"),
              ("seven points", "type's steps"), ("Made-up setting", "one line"), ("too short", ""),
              ("MADE-UP OFFSIDE", "left edge"), ("left of", "page's colour"))
    for first, second in wanted:
        if not any(first in p and second in p for p in said):
            problems.append("%s: the composition check missed a planted %r (%s): it said %s"
                            % (tag, first, second, said))
    # A short page of boxes: a card for one key and its line, then two cards of a line each, all across the column.
    from opendmt3.client.pages.common import PAIR_FROM
    for child in content.winfo_children():
        child.destroy()
    lone = widgets.Card(content, app.ui, title="Made-up lone key")
    lone.pack(fill="x", pady=(0, app.ui.px(16)))
    tk.Label(lone.body, text="A made-up line", font=app.fonts.body, bg=theme.PANEL, fg=theme.TEXT).pack(anchor="w")
    widgets.Button(lone.body, app.ui, "Made-up key", lambda: None).pack(anchor="w")
    for i, title in enumerate(("Made-up list one", "Made-up list two")):
        listed = widgets.Card(content, app.ui, title=title)
        listed.pack(fill="x", pady=(0, app.ui.px(16) if i == 0 else 0))
        tk.Label(listed.body, text="Made-up words", font=app.fonts.body, bg=theme.PANEL, fg=theme.TEXT).pack(
            anchor="w")
        tk.Label(listed.body, text="More made-up words", font=app.fonts.body, bg=theme.PANEL, fg=theme.TEXT).pack(
            anchor="w")
    settle(app)
    label = "%s_planted-boxes" % tag
    shot(app, out, label)
    said = compose.check(app, label, screen_reader())
    wanted = [("MADE-UP LONE KEY", "one control")]
    if content.winfo_width() >= app.ui.px(PAIR_FROM):
        wanted.append(("3 cards across the whole column", "list of boxes"))
    for first, second in wanted:
        if not any(first in p and second in p for p in said):
            problems.append("%s: the composition check missed a planted %r (%s): it said %s"
                            % (tag, first, second, said))
    # Two cards side by side that end apart, and a key in a card's cut corner (flush against the card's right edge).
    for child in content.winfo_children():
        child.destroy()
    row = tk.Frame(content, bg=content.cget("bg"))
    row.pack(fill="x")
    tall = widgets.Card(row, app.ui, title="Made-up tall")
    tall.pack(side="left", anchor="n", padx=(0, app.ui.px(16)))
    for words in ("One made-up line", "Another made-up line", "A third made-up line"):
        tk.Label(tall.body, text=words, font=app.fonts.body, bg=tall.face, fg=theme.TEXT).pack(anchor="w")
    short = widgets.Card(row, app.ui, title="Made-up short")
    short.pack(side="left", anchor="n")
    tk.Label(short.body, text="One made-up line", font=app.fonts.body, bg=short.face, fg=theme.TEXT).pack(anchor="w")
    widgets.Button(short.head, app.ui, "Cornered", lambda: None, size="small").pack(side="right", padx=0)
    settle(app)
    label = "%s_planted-corner" % tag
    shot(app, out, label)
    said = compose.check(app, label, screen_reader())
    for first, second in (("'Cornered'", "cut corner"), ("MADE-UP TALL", "end")):
        if not any(first in p and second in p for p in said):
            problems.append("%s: the composition check missed a planted %r (%s): it said %s"
                            % (tag, first, second, said))
    app.go("controls")
    settle(app)


def planted_edges_check(app, out, tag, problems):
    """spacing.py's edges tried on a page made up to fail them, at this run's own fonts and scale: a rule five pixels in from
    the card's other rule, a key four pixels under a field, words right under a rule, a field three pixels in from the card's
    padding, a key five pixels under the card's top edge, and a card six pixels under the page's head. Each must be said;
    the run's own page must be said of nothing."""
    import tkinter as tk
    from opendmt3.client import theme
    app.go("controls")
    settle(app)
    clean = spacing.check(app.root, app.ui, "%s_controls" % tag)
    if clean:
        problems.append("%s: the check of the boxes' room says of a page as it is: %s" % (tag, clean[0]))
    px, content = app.ui.px, app.body.inner.winfo_children()[0]
    for child in content.winfo_children():
        child.destroy()
    # The page's own room over its first card, all but six pixels of it taken back.
    room = content.pack_info()["pady"]
    content.pack_configure(pady=(px(6), 0))
    made = widgets.Card(content, app.ui, title="Made-up edges")
    made.pack(fill="x")
    made.action("Made-up action", lambda: None).pack_configure(pady=(px(5), 0))
    tk.Label(made.body, text="Made-up words", font=app.fonts.body, bg=made.face, fg=theme.TEXT).pack(anchor="w")
    widgets.divider(made.body, app.ui)
    tk.Label(made.body, text="Words on a rule", font=app.fonts.body, bg=made.face, fg=theme.TEXT).pack(anchor="w")
    widgets.divider(made.body, app.ui, pady=0)
    short = widgets.divider(made.body, app.ui)
    short.pack_configure(padx=(px(5), 0))
    field = widgets.Field(made.body, app.ui, width=20)
    field.pack(anchor="w", padx=(px(3), 0))
    widgets.Button(made.body, app.ui, "Made-up key", lambda: None).pack(anchor="w", pady=(px(4), 0))
    settle(app)
    label = "%s_planted-edges" % tag
    shot(app, out, label)
    said = spacing.check(app.root, app.ui, label)
    wanted = (("ScrollArea", "runs 6 px"), ("Made-up action", "runs"), ("Words on a rule", "from a rule"),
              ("Frame", "starts 5 px off"), ("Field", "starts 3 px off"), ("Made-up key", "runs 4 px"))
    for first, second in wanted:
        second = second if app.ui.scale == 1.0 else second.split()[0]
        if not any(first in p and second in p for p in said):
            problems.append("%s: the check of the boxes' room missed a planted %r (%s): it said %s"
                            % (tag, first, second, said))
    content.pack_configure(pady=room)
    app.go("controls")
    settle(app)


def planted_check(app, out, tag, problems):
    """The check for hidden content (hidden) tried on a page made up to need it, at this run's own fonts and scale:
    eighty made-up lines, taller than any window (forty fit the large size beside the menu column), where the page goes.
    In the page's scroll area they scroll, and nothing may be said; in a scroll area that cannot scroll (its region cut
    to what shows, so no scroll bar) the lines below must be said hidden; in a plain box where the scroll area stands (a
    page built without widgets.ScrollArea) the lines its box has no room for must be said too. A check that missed
    either would pass a page whose foot no player can reach."""
    import tkinter as tk
    from opendmt3.client import theme
    area = app.body

    def lines(parent):
        # The made-up page: plain lines in the page's text, one under another.
        for i in range(80):
            tk.Label(parent, text="Made-up line %d of a page taller than the window" % (i + 1), font=app.fonts.body,
                     fg=theme.TEXT, bg=theme.BG, anchor="w").pack(fill="x")

    def found(name):
        # What the check says of the made-up lines as the window is now, shot for a look; kept apart from the run's
        # problems (the rest of the window is measured on its own screens).
        app.root.update()
        said = []
        hidden(app, name, said)
        shot(app, out, name)
        return [p for p in said if "Made-up line" in p]

    app.go("play")
    settle(app)
    for child in area.inner.winfo_children():
        child.destroy()
    lines(area.inner)
    app.root.update()
    area.to_top()
    scrolls = found("%s_planted-scrolls" % tag)
    if scrolls:
        problems.append("%s: the check for hidden content said a page that scrolls is hidden: %s" % (tag, scrolls[0]))
    # The same page with its scroll region cut to the area that shows: the bar goes, and the lines below with it. The
    # content's own region comes back whenever the content frame changes size (the bar leaving widens it), so the
    # area forgets that while the cut is measured, and takes it back after.
    # The page's head is drawn again for a new width and sets the region too (widgets.ScrollArea.set_head): the area
    # draws none while the cut is measured either.
    regrow, redraw = area.inner.bind("<Configure>"), area.on_width
    area.inner.unbind("<Configure>")
    area.on_width = None
    try:
        area.canvas.configure(scrollregion=(0, 0, area.canvas.winfo_width(), area.canvas.winfo_height()))
        stuck = found("%s_planted-cannot-scroll" % tag)
    finally:
        area.inner.bind("<Configure>", regrow)
        area.on_width = redraw
    if not any("hidden below with no way to scroll to it" in p for p in stuck):
        problems.append("%s: the check for hidden content missed a page that cannot scroll (%d said)"
                        % (tag, len(stuck)))
    # In a plain box where the scroll area stands: pack runs out of room and leaves the last lines off the screen.
    area.pack_forget()
    plain = tk.Frame(area.master, bg=theme.BG)
    plain.pack(fill="both", expand=True)
    lines(plain)
    boxed = found("%s_planted-no-scroll-area" % tag)
    if not any("no room left for it" in p or "cut at its foot" in p for p in boxed):
        problems.append("%s: the check for hidden content missed a page without a scroll area (%d said)"
                        % (tag, len(boxed)))
    # The window as it was: the scroll area back beside the menu column, as make_page packs it, and PLAY in it with
    # its scroll region the content's own again.
    plain.destroy()
    area.pack(side="left", fill="both", expand=True)
    app.go("play")
    settle(app)
    area.canvas.configure(scrollregion=area.canvas.bbox("all"))
    app.root.update()
    # The menu column's check (rail_problems) tried on names made taller than the column holds: they run under its
    # foot, and it must say so (a check that missed it would pass a menu PLAY covers).
    rail = app.rail
    kept = rail.list.row
    rail.list.row = app.ui.px(120)
    rail.list.configure(height=rail.list._height())
    app.root.update()
    said = []
    rail_problems(app, "%s_planted-rail" % tag, said)
    # Back as the column fits it (the list's height alone changed: nothing told the column).
    rail.list.row = kept
    rail.list.configure(height=rail.list._height())
    rail.fit()
    app.root.update()
    if not any("run" in p and "under its foot" in p for p in said):
        problems.append("%s: the check of the menu column missed names under its foot (%d said)" % (tag, len(said)))


def guide_states_check(app, out, tag, problems):
    """LOG IN in the guide on another server (not connected yet) and offline, which its own run never showed: with no
    way on, the step says what lets it go on; offline, Next is lit and nothing more is asked."""
    guide, w = app.guide, app.words
    kept = (app.state.mode, app.state.server_url, app.state.remote, app.state.player)
    try:
        app.state.mode, app.state.server_url, app.state.remote, app.state.player = "server", None, None, None
        guide.show(guide.index)
        settle(app)
        shot(app, out, "%s_guide4-server" % tag)
        measure(app, "%s_guide4-server" % tag, problems)
        if w("guide.login.need.server") not in labels(app) or guide.next_button.enabled:
            problems.append("%s_guide4-server: Next is %s and the step %s what lets it go on" % (
                tag, "lit" if guide.next_button.enabled else "off",
                "says" if w("guide.login.need.server") in labels(app) else "does not say"))
        # Connected with nobody signed in: the sign-in's group whole on the screen at every size.
        app.state.server_url = "http://192.168.0.10:4730"
        app.state.remote = {"game": "192.168.0.10:4725", "version": "0.3.0"}
        guide.show(guide.index)
        settle(app)
        label = "%s_guide4-server-connected" % tag
        shot(app, out, label)
        measure(app, label, problems)
        forms = [x for x in widgets_of(app.root) if isinstance(x, widgets.Form) and "online.id" in x.fields
                 and "online.dj" not in x.fields and x.winfo_ismapped()]
        if not forms:
            problems.append("%s: no sign-in form in the guide's LOG IN while connected" % label)
        else:
            sign_in_card_whole(forms[0], label, problems)
        app.state.server_url, app.state.remote = None, None
        app.state.mode = "offline"
        guide.show(guide.index)
        settle(app)
        shot(app, out, "%s_guide4-offline" % tag)
        measure(app, "%s_guide4-offline" % tag, problems)
        if not guide.next_button.enabled or w("guide.login.need") in labels(app):
            problems.append("%s_guide4-offline: offline does not let the guide go on" % tag)
    finally:
        app.state.mode, app.state.server_url, app.state.remote, app.state.player = kept
        guide.show(guide.index)
        settle(app)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--lang", default="en")
    parser.add_argument("--size", default="1180x760")
    # Every page at every window width (resize_check): once a language is enough, the widths are the same at any
    # height, so the runner asks for it at one size.
    parser.add_argument("--resize", action="store_true")
    # Every guide step and page again at the smallest size the window takes (at_smallest): the Wine run, whose one
    # size is the launcher's own, asks for it (the Linux run has a run at the smallest size of its own).
    parser.add_argument("--smallest", action="store_true")
    args = parser.parse_args()
    if not safety.on_virtual_display():
        sys.exit("refusing: this opens windows; run it through tests/e2e/ui/run.sh")
    # Every dialog the run measures (the launcher's and the installer's) is held to compose.py's keys and words too:
    # what its own layout_problems says, then a page key's size and centring for its keys, and its tab's size.
    from opendmt3.client import dialogs as dialog_module
    measured = dialog_module.Dialog.layout_problems

    def with_composition(dialog):
        return measured(dialog) + compose.check_dialog(dialog, dialog.ui, "dialog")
    dialog_module.Dialog.layout_problems = with_composition
    if sys.platform == "win32":
        # As the launcher does before its first window: Windows' own pixels at any scaling, not a stretched copy.
        from opendmt3.client import main as launcher_main
        launcher_main._dpi_aware()
    os.makedirs(args.out, exist_ok=True)
    # Five minutes with no new screenshot: the stack is printed and the run ends (STALL).
    faulthandler.dump_traceback_later(STALL, exit=True)
    rng = random.Random(7)
    table = bytes(rng.randrange(256) for _ in range(256))
    home = tempfile.mkdtemp()
    os.environ["HOME"] = home
    os.environ["OPENDMT3_CONFIG_DIR"] = os.path.join(home, "config")
    # The game where people keep it: on the Desktop, two levels inside the folder it came in, and archives in
    # Downloads. Windows' search looks in the Desktop and Downloads Windows names (known folders, not HOME): there,
    # inside the Wine prefix of tests/e2e/ui/run_wine.sh.
    PLACES["Desktop"], PLACES["Downloads"] = os.path.join(home, "Desktop"), os.path.join(home, "Downloads")
    if sys.platform == "win32":
        from opendmt3.client import find
        for name, guid in (("Desktop", find.DESKTOP), ("Downloads", find.DOWNLOADS)):
            PLACES[name] = find.known_folder(guid)
            # A profile Wine has just made may not have them yet; Windows makes them at a first sign-in.
            os.makedirs(PLACES[name], exist_ok=True)
        # Wine's Z: is its door to the container's own files (the repository is mounted there), which no player's
        # PC has: the search looks through the profile's folders and C:, as on a PC with one drive.
        find.drives = lambda: ["C:\\"]
    desktop = PLACES["Desktop"]
    root = os.path.join(desktop, "TECHNIKA 3", "unpacked", "game")
    make_game(root, table, rng)
    stand_in(root, table)
    # Every other form the guide must tell apart, beside it and in Downloads.
    made = make_intake(desktop, PLACES["Downloads"], table, rng)
    made["root"] = root
    from opendmt3.client import state as st
    from opendmt3.client.app import LauncherApp
    problems = []
    w, h = (int(x) for x in args.size.split("x"))
    tag = "%s-%s" % (args.lang, args.size)

    # ---- the first-start guide, every step
    s = st.LauncherState()
    s.language = args.lang
    s.save()
    app = LauncherApp(s)
    app.root.geometry("%dx%d+0+0" % (w, h))
    import traceback

    def callback_error(kind, value, tb):
        problems.append("callback error: %s" % "".join(traceback.format_exception_only(kind, value)).strip())
        traceback.print_exception(kind, value, tb)

    app.root.report_callback_exception = callback_error
    guide = app.guide
    from opendmt3.client import guide as guide_module
    # Only the cards' screens (DISC CHECK, the unpacking, the Game page), or only the cards themselves (the variants'
    # comparison: DISC CHECK's list and the Game page), or only the sign-in on another server (signin).
    only = os.environ.get("OPENDMT3_SHOTS_ONLY", "")
    only_cards = only in ("cards", "variants")
    for i in range(len(guide_module.STEPS)):
        if (only_cards or only == "signin") and i > 1:
            break
        if i == 1:
            # DISC CHECK on a PC with nothing in the usual places, first: the step says so and where to choose one,
            # and Next waits. Then the list is made anew for the search that finds the made-up folders.
            from opendmt3.client import find, found_list
            paths, find.paths = find.paths, lambda where=None, depth=None, cancel=None: iter(())
            try:
                guide.show(1)
                settle(app, 10)
                shot(app, args.out, "%s_guide2-none" % tag)
                measure(app, "%s_guide2-none" % tag, problems)
                if app.words("guide.2.none") not in labels(app) or guide.next_button.enabled:
                    problems.append("%s_guide2-none: with nothing found the step %s so and Next is %s" % (
                        tag, "says" if app.words("guide.2.none") in labels(app) else "does not say",
                        "lit" if guide.next_button.enabled else "off"))
                # Drawn, not said: the list's place under its name, sunken and empty with the places looked in, and
                # the two ways to choose one under it, side by side, one height, each with its key.
                from opendmt3.client import cards as card_module, i18n as words_module
                shown = [x for x in widgets_of(app.root) if x.winfo_ismapped()]
                slots = [x for x in shown if isinstance(x, card_module.EmptySlot)]
                name = words_module.english_of(app.words("guide.2.found")).upper()
                if len(slots) != 1 or name not in [getattr(x, "words", None) for x in shown]:
                    problems.append("%s_guide2-none: the list's place is not drawn empty under its name" % tag)

                def card_of(widget):
                    """The card a widget is on (None: on none)."""
                    while widget is not None and not isinstance(widget, widgets.Card):
                        widget = widget.master
                    return widget
                ways = [button(app, app.words(k)) for k in ("guide.2.choose", "intake.choose_archive")
                        if app.words(k) in labels(app)]
                tiles = [card_of(x) for x in ways]
                if (len(ways) != 2 or None in tiles or tiles[0] is tiles[1]
                        or abs(tiles[0].winfo_rooty() - tiles[1].winfo_rooty()) > 1
                        or abs(tiles[0].winfo_height() - tiles[1].winfo_height()) > 1
                        or abs(ways[0].winfo_rooty() - ways[1].winfo_rooty()) > 1):
                    problems.append("%s_guide2-none: the two ways to choose one are not side by side, one height, "
                                    "their keys on one line" % tag)
            finally:
                find.paths = paths
                guide.found.stop()
                guide.found = found_list.FoundList(app, on_update=guide._update_next)
        if i:
            guide.show(i)
        if i == 1:
            # The search runs on a thread, then each path found is looked at (archives by 7-Zip): wait for it all.
            settle(app, 40)
            guide.show(1)
            disc_check(app, args.out, tag, made, problems)
        settle(app)
        name = "%s_guide%d" % (tag, i + 1)
        shot(app, args.out, name)
        measure(app, name, problems)
        if args.smallest:
            at_smallest(app, args.out, name, problems)
        if i == 1 and only != "variants":
            unpack_check(app, args.out, tag, made, problems)
        if guide_module.STEPS[i] == "login":
            # Before a player is made Next is off: the step says what lets it go on.
            if app.words("guide.login.need") not in labels(app) or guide.next_button.enabled:
                problems.append("%s: LOG IN with no player does not say what lets the guide go on" % name)
            guide_states_check(app, args.out, tag, problems)
            # A player made through the form, as a person would: the list and the radio then show.
            store = app.players()
            store.create("NOVA", "pass1234", "DJ NOVA")
            store.db.close()
            guide._choose_player("NOVA")
            settle(app)
            name = "%s_guide%d-player" % (tag, i + 1)
            shot(app, args.out, name)
            measure(app, name, problems)
            if app.words("guide.login.need") in labels(app) or not guide.next_button.enabled:
                problems.append("%s: with a player chosen the guide still waits" % name)
        if i == len(guide_module.STEPS) - 1:
            # STAGE START: what PLAY makes ready by itself is one line, and the way to the launcher without playing.
            said = labels(app)
            for key in ("play.rest", "guide.4.launcher"):
                words = app.words(key) + (" \u203a" if key == "guide.4.launcher" else "")
                if words not in said:
                    problems.append("%s: the last step does not say %r" % (name, words))
            if sum(1 for text in said if text.endswith("  \u00b7  " + app.words("play.will_change"))) > 1:
                # One alone is said by its name; several are the one line (they were six, each "PLAY makes it").
                problems.append("%s: the last step lists each thing PLAY makes ready" % name)
    guide.finish(play=False)
    if only_cards:
        game_page_check(app, args.out, tag, problems)
        app.root.destroy()
        return finish(args.out, tag, problems)
    if only == "signin":
        # The sign-in on another server alone: each state a person meets, then the server's other ways in (the
        # browser, a code and its QR dialog).
        signin_states_check(app, args.out, tag, problems)
        signin_ways_check(app, args.out, tag, problems)
        app.root.destroy()
        return finish(args.out, tag, problems)
    # NOVA's plays over the last weeks, for the Records page (its chart and lists).
    import time as _time
    plays = app.host.records()
    try:
        store = app.players()
        nova = store.by_login("NOVA")
        store.db.close()
        # Each cleared stage in a session of a few minutes (a card login to the game's end), as the server keeps
        # them: 14 stages, 14 sessions, about an hour played (the page once showed 14 stages in 0 sessions).
        from opendmt3.server.services import activity as _activity
        sessions = _activity.Activity(plays.db)
        for n in range(14):
            at = _time.time() - n * 5 * 86400
            session = sessions.start("127.0.0.1", nova["id"], at=at - 240)
            # Every rank and trophy a list may have to show: STAR and POP stages from a perfect play down, a CLUB set
            # (its score a digit longer) with an all combo and one without, and a play an old server kept with its
            # score alone.
            if n == 12:
                mode, play = 0, {"song": 1, "pattern": 1, "score": 212345, "counts": [0] * 7, "raw": bytes(47)}
            elif n in (2, 9):
                mode, play = 2, results.club_set(2, [(1, 1, 281000 + n), (2, 2, 290100), (3, 1, 266000), (4, 2, 299000)],
                                                 410 + n, all_combo=n == 2)
            else:
                mode, bad = n % 2, (0, 0, 4, 1, 9, 30, 55)[n % 7]
                play = results.stage(mode, 1 + n % 4, 1 + n % 3, 291000 - n * 6337, (bad // 2, bad - bad // 2, bad,
                                                                                  bad * 2, 420), 480 - 30 * n, 1200, 4800)
            plays.add(nova["id"], "127.0.0.1:1", mode, play, at=at, session_id=session)
            sessions.end(session, "127.0.0.1", at=at + 30)
    finally:
        plays.db.close()
    # The DJ card's tables as --catalog leaves them (made up: experience points and level steps only), and a
    # comment as long as the game takes: the Records page then shows a level and the comment beside the name.
    import json as _json
    from opendmt3.server.services import cards as _cards
    data_dir = os.path.dirname(app.host.path)
    with open(os.path.join(data_dir, _cards.FILE), "w") as f:
        _json.dump({"icon": [], "plate": [], "pattern": [],
                    "points": {str(n): [n + 9 - rank for rank in range(9)] for n in range(1, 5)},
                    "levels": [12, 42, 92, 162, 252, 362, 492, 642, 812, 1002]}, f)
    store = app.players()
    store.db.execute("UPDATE accounts SET comment = ? WHERE login_id = 'NOVA'", ("가나다라마바사아자차카타",))
    store.db.close()
    # ---- every page of the launcher
    from opendmt3.client.app import NAV
    columns = {}
    for page in NAV:
        app.go(page)
        settle(app)
        name = "%s_%s" % (tag, page)
        shot(app, args.out, name)
        measure(app, name, problems)
        columns[page] = control_columns(app)
        if page == "screen":
            # The longest page, taller than the window at every size: its scroll bar pages and drags.
            scroll_check(app, name, problems)
        # Each drop-down on the page opened and measured (a list behind another box, or off the screen, fails).
        dropdowns_check(app, args.out, name, problems)
        if args.smallest:
            at_smallest(app, args.out, name, problems)
    # The pages that stand together share one column for their settings' controls.
    from opendmt3.client import pages as page_modules
    for group in page_modules.common.GROUPS:
        seen = {page: columns.get(page) for page in group if columns.get(page)}
        if len(set(x for xs in seen.values() for x in xs)) > 1:
            problems.append("%s: the controls start at different places on %s: %r" % (tag, "/".join(group), seen))
    # A choice that brings rows makes its own card only; a drop-down chosen by keys; a form's error under its field;
    # a week of the RECORDS chart chosen without a pointer.
    interactions_check(app, args.out, tag, problems)
    # This PC's server's admin pages, opened from ONLINE's Players card.
    admin_link_check(app, args.out, tag, problems)
    # The cabinet's lamps after the player who plays is deleted.
    lamps_check(app, args.out, tag, problems)
    game_page_check(app, args.out, tag, problems)
    play_states_check(app, args.out, tag, made, problems)
    # The Launcher page's end: the licence and the two notice lines, as OpenDMTQ words them.
    app.go("about")
    settle(app)
    app.body.canvas.yview_moveto(1.0)
    wait_out(app, 0.15)
    shot(app, args.out, tag + "_about-notice")
    measure(app, tag + "_about-notice", problems)
    notice = [x for x in widgets_of(app.root) if x.winfo_class() == "Label" and x.cget("text") == app.words("about.notice")]
    if len(notice) != 1 or len(app.words("about.notice").split("\n")) != 2:
        problems.append("%s: the Launcher page does not show the two notice lines" % tag)
    # ---- the PLAY page after a session with cleared stages (a long title wraps beside its score): six kept, three
    #      listed, six where the window is tall
    app.state.last_session = {"seconds": 754, "exit_code": 0, "dumps": 0, "crashed": False, "plays": [
        {"title": "An Extremely Long Made-up Song Title That Wraps Over Lines (Extended Mix)", "pattern": 3,
         "score": 287654, "rank": "A++", "combo": 1204, "trophy": "silver"},
        {"title": "가나다라마바사아자차카타파하", "pattern": 1, "score": 4530}] + [
        {"title": "Made-up Song %d" % n, "pattern": n % 4 + 1, "score": 50000 * n, "rank": "S A++ B C".split()[n - 3],
         "combo": 100 * n, "trophy": ("all_combo", "silver", "bronze", None)[n - 3]} for n in range(3, 7)]}
    app.go("play")
    settle(app)
    shot(app, args.out, tag + "_play-session")
    measure(app, tag + "_play-session", problems)
    listed = [x for x in labels(app) if x.startswith("Made-up Song ") or x == "가나다라마바사아자차카타파하"
              or x.startswith("An Extremely Long")]
    wanted = 6 if app.root.winfo_height() >= app.ui.px(900) else 3
    if len(listed) != wanted:
        problems.append("%s_play-session: LAST GAME lists %d plays at %dx%d, not %d"
                        % (tag, len(listed), app.root.winfo_width(), app.root.winfo_height(), wanted))
    if args.smallest:
        at_smallest(app, args.out, tag + "_play-session", problems)
    # ---- PLAY whole at the size the launcher opens at, and the check for hidden content tried on a made-up page
    play_fits_check(app, args.out, tag, problems)
    planted_check(app, args.out, tag, problems)
    planted_composition_check(app, args.out, tag, problems)
    planted_edges_check(app, args.out, tag, problems)
    # ---- another server: not connected, connected, signed in (no network: the remembered state is drawn)
    for name, url, remote_state in (
            ("server-none", None, None),
            ("server-connected", "http://192.168.0.10:4730", {"game": "192.168.0.10:4725", "version": "0.3.0"}),
            ("server-signed", "http://192.168.0.10:4730", {"game": "192.168.0.10:4725", "version": "0.3.0",
                                                          "login_id": "WWWWWWWW", "dj_name": "가나다라마바사아",
                                                          "card": "1" * 20, "token": "t"}),
            # Signed in as the server's admin: the Game page offers to send it the song list.
            ("server-admin", "http://192.168.0.10:4730", {"game": "192.168.0.10:4725", "version": "0.3.0",
                                                         "login_id": "BOSS", "dj_name": "BOSS", "card": "2" * 20,
                                                         "token": "t", "is_admin": True})):
        app.state.mode, app.state.server_url, app.state.remote = "server", url, remote_state
        app.state.save()
        # As the Online page does after a change: the ready check now has its line for the sign-in.
        app.refresh_checks()
        for page in (("online", "game") if name == "server-admin" else ("online", "play", "records")):
            app.go(page)
            settle(app)
            shot(app, args.out, "%s_%s-%s" % (tag, page, name))
            measure(app, "%s_%s-%s" % (tag, page, name), problems)
    # ---- the sign-in on another server in each state a person meets (the server made up: no network)
    signin_states_check(app, args.out, tag, problems)
    # ---- the server's other ways in: the browser and a code (its dialog with the QR code)
    signin_ways_check(app, args.out, tag, problems)
    # ---- the connection test on ONLINE, against made-up servers on this machine: each outcome's card
    server_test_check(app, args.out, tag, problems)
    # ---- TS-LAUNCHER-21: PLAY on another server that does not answer (no network here) stops, saying why
    app.go("play")
    settle(app)
    app.play()
    end = time.time() + 20
    while time.time() < end and app.busy:
        app.root.update()
        time.sleep(0.05)
    settle(app)
    shot(app, args.out, tag + "_play-server-down")
    measure(app, tag + "_play-server-down", problems)
    if app.status_tone != "bad" or app.session is not None:
        problems.append("PLAY on a server that does not answer: %r (%s), a game %s"
                        % (app.status_text, app.status_tone, "started" if app.session else "did not start"))
    app.state.mode = "this_pc"
    app.refresh_checks()
    # ---- TS-LAUNCHER-20: the last session ended in a crash
    app.state.last_session = {"seconds": 42, "exit_code": -1073741819, "dumps": 1, "crashed": True, "plays": []}
    app.go("play")
    settle(app)
    shot(app, args.out, tag + "_play-crashed")
    measure(app, tag + "_play-crashed", problems)
    # ---- the Sound page after a game: Low latency's line with the steps the last game's sound went in (a 48 kHz
    #      device whose driver allowed 128 frames), its hint the longest it gets; and with the Mixer on OpenAL Soft
    #      when it did not open (DirectSound played), the Mixer's line too
    app.state.last_session = {"seconds": 300, "exit_code": 0, "dumps": 0, "crashed": False, "plays": [],
                              "sound_engine": {"result": "held", "output": "default", "rate": 48000, "default": 480,
                                               "step": 16, "min": 128, "max": 480, "before": 480, "asked": 128,
                                               "got": 128, "hr": "0x00000000"},
                              "sound_mixer": {"chosen": "openal", "played": "directsound", "output": "default",
                                              "device": "{00000000-0000-0000-0000-000000000000}", "failed": "device",
                                              "hr": "0x88780078"}}
    for mixer, name in (("directsound", "_sound-last-game"), ("openal", "_sound-mixer-fell-back"),
                        ("openal-exclusive", "_sound-exclusive")):
        # Each mixer with the last game's lines; Low latency's row stays for every mixer (with Exclusive it does not
        # apply, as its hint says).
        app.state.set_value("sound_path", mixer)
        app.go("sound")
        settle(app)
        shot(app, args.out, tag + name)
        measure(app, tag + name, problems)
        if mixer == "openal":
            # The mixer that did not open is said on a line of its own with the amber lamp, not in the grey hint.
            lines = [x for x in widgets_of(app.root) if isinstance(x, widgets.Said) and x.winfo_ismapped()
                     and x.text == app.words("sound.mixer.fell_back")]
            if not lines or lines[0].tone != "warn":
                problems.append("%s%s: the mixer that fell back is not said on its own amber line" % (tag, name))
        if args.smallest:
            at_smallest(app, args.out, tag + name, problems)
    app.state.set_value("sound_path", "directsound")
    app.state.last_session = None
    # ---- PLAY's progress look: what PLAY does until the game starts (here at the client's copy), on its track
    from opendmt3.client import getting_ready
    ready = getting_ready.Shown(app)
    ready.at("client")
    wait_out(app, 0.6)
    shot(app, args.out, tag + "_play-getting-ready")
    problems.extend("%s_play-getting-ready: %s" % (tag, p) for p in ready.dialog.layout_problems())
    if ready.dialog.fraction is None or not ready.dialog.status:
        problems.append("%s_play-getting-ready: no share on the track or no line under it" % tag)
    ready.close()
    if app.dialog is not None:
        problems.append("%s_play-getting-ready: the progress look stayed after PLAY" % tag)
    # ---- this PC's server opened to the other PCs at home (no network in the container: no home address)
    app.set_lan(True)
    settle(app, 8)
    app.go("online")
    settle(app)
    shot(app, args.out, tag + "_online-home")
    measure(app, tag + "_online-home", problems)
    # Open, with no address to reach it at: said as that on the page and on the status line, in the colour of
    # something to look at (it was green, "open to the other PCs", over a list of no address).
    if (app.words("online.home.none") not in labels(app) or app.status_tone != "warn"
            or app.status_text != app.words("online.home.open.no_address")):
        problems.append("%s_online-home: with no network address the page says %r (%s)"
                        % (tag, app.status_text, app.status_tone))
    app.set_lan(False)
    settle(app, 4)
    # ---- the screen page in window mode (the size row appears)
    app.changed("display_mode", "window")
    app.go("screen")
    settle(app)
    shot(app, args.out, tag + "_screen-window")
    measure(app, tag + "_screen-window", problems)
    # A screen whose rate is not known (as here, off Windows) or not a whole multiple of 60 from 120 up: no motion
    # clarity row.
    if app.words("screen.motion") in labels(app):
        problems.append("%s_screen-window: a motion clarity row on a screen with no such rate" % tag)
    # ---- the screen page with a filter that sharpens (the sharpness row appears), on top of window mode's size row,
    # and on a 240 Hz main screen (the motion clarity row appears), so the longest form of the page is measured too
    from opendmt3.client import window_room
    rate, main = window_room.refresh_rate, window_room.main_screen
    window_room.refresh_rate = lambda: 240
    # On Windows 11's dynamic refresh rate (60 Hz given to programs, 240 on the cable): the row's longest hint, which
    # says what of Windows' to change.
    window_room.main_screen = lambda: {"name": "DISPLAY1", "main": True, "size": (1920, 1080), "current": 60,
                                       "highest": 240, "signal": 240, "advice": window_room.DYNAMIC}
    # The screen's own rate given back whatever happens while the page is measured at 240 Hz.
    try:
        app.changed("upscale", "fsr1")
        app.go("screen")
        settle(app)
        shot(app, args.out, tag + "_screen-sharpness")
        measure(app, tag + "_screen-sharpness", problems)
        if app.words("screen.motion") not in labels(app):
            problems.append("%s_screen-sharpness: no motion clarity row on a 240 Hz screen" % tag)
        if not any(app.words("screen.motion.hint.dynamic", now=60, hz=240) in t for t in labels(app)):
            problems.append("%s_screen-sharpness: the motion clarity row does not say dynamic refresh rate's 60 Hz" % tag)
        # The Songs row there: 60 Hz, Windows' dynamic refresh rate keeping the screen's 240 from programs, and the
        # one key that opens Windows' display settings.
        songs_row_check(app, tag + "_screen-sharpness", "dynamic", True, problems)
    finally:
        window_room.refresh_rate, window_room.main_screen = rate, main
    # Back to the default, so the screens after this one look as before.
    app.changed("upscale", choices.UPSCALE_DEFAULT)
    songs_states_check(app, args.out, tag, problems, args.smallest)
    # ---- the screen page with the game drawn at the screen's size: the upscale filter's rows leave, its hint says why
    app.changed("render_size", "display")
    app.go("screen")
    settle(app)
    shot(app, args.out, tag + "_screen-display")
    measure(app, tag + "_screen-display", problems)
    # There the game's own pictures have a row: enlarged chosen, it says how; the game's own size takes the row and keeps
    # the choice.
    rows = [x for x in widgets_of(app.root) if isinstance(x, widgets.Segmented)
            and [value for value, _ in x.options] == list(choices.TEXTURES)]
    if not rows:
        problems.append("%s_screen-textures: no row for the textures" % tag)
    else:
        rows[0].focus_force()
        wait_out(app, 0.1)
        rows[0].event_generate("<End>")
        wait_out(app, 0.3)
        app.body.show(app.root.focus_get(), margin=app.ui.px(16), below=app.ui.px(120))
        wait_out(app, 0.2)
    shot(app, args.out, tag + "_screen-textures")
    measure(app, tag + "_screen-textures", problems)
    if app.state.values["textures"] != "2x" or app.words("screen.textures.hint.2x") not in labels(app):
        problems.append("%s_screen-textures: enlarged not kept, or its line not there" % tag)
    app.changed("render_size", choices.RENDER_SIZE_DEFAULT)
    app.go("screen")
    settle(app)
    if app.words("screen.textures") in labels(app) or app.state.values["textures"] != "2x":
        problems.append("%s_screen-textures: the game's own size left the textures' row, or forgot its choice" % tag)
    app.changed("textures", choices.TEXTURES_DEFAULT)
    # ---- supersampling chosen in the drop-down, as a person does: Drawn at moves to the screen's size, the upscale
    # filter's rows leave, the line under the drop-down says how it draws; then the game's own size ends it
    app.go("screen")
    settle(app)
    select = [x for x in widgets_of(app.root) if isinstance(x, widgets.Select) and x.winfo_viewable()][-1]
    select.focus_force()
    wait_out(app, 0.1)
    select.choose([value for value, _ in select.options].index("ssaa-4x"))
    wait_out(app, 0.3)
    # The card in sight, the drop-down at the foot of it (the wheel's way there; the row's line below it too).
    app.body.show(app.root.focus_get(), margin=app.ui.px(16), below=app.ui.px(48))
    wait_out(app, 0.2)
    shot(app, args.out, tag + "_screen-ssaa")
    measure(app, tag + "_screen-ssaa", problems)
    if (app.state.values["antialiasing"], app.state.values["render_size"]) != ("ssaa-4x", "display"):
        problems.append("%s_screen-ssaa: kept as %s at %s" % (tag, app.state.values["antialiasing"],
                                                              app.state.values["render_size"]))
    if not any(app.words("screen.antialiasing.hint.ssaa", n=4) in t for t in labels(app)):
        problems.append("%s_screen-ssaa: the row does not say how it draws" % tag)
    if app.words("screen.upscale") in labels(app):
        problems.append("%s_screen-ssaa: the upscale filter's row is still there" % tag)
    if not isinstance(app.root.focus_get(), widgets.Select):
        problems.append("%s_screen-ssaa: the keyboard left the drop-down (on %r)" % (tag, app.root.focus_get()))
    app.changed("render_size", "game")
    if app.state.values["antialiasing"] != "off":
        problems.append("%s_screen-ssaa: the game's own size kept %s" % (tag, app.state.values["antialiasing"]))
    # ---- the bars: the blurred picture chosen says what it is; with the picture filling the screen the row leaves
    app.go("screen")
    settle(app)
    app.changed("bars", "blur")
    app.go("screen")
    settle(app)
    bars = [x for x in widgets_of(app.root) if x.winfo_class() == "Label" and words_of(x) == app.words("screen.bars")]
    if not bars or app.words("screen.bars.hint.blur") not in labels(app):
        problems.append("%s_screen-bars: the bars' row or its line is not there" % tag)
    else:
        app.body.show(bars[0], margin=app.ui.px(16), below=app.ui.px(120))
        wait_out(app, 0.2)
    shot(app, args.out, tag + "_screen-bars")
    measure(app, tag + "_screen-bars", problems)
    shape = next(x for x in widgets_of(app.root) if isinstance(x, widgets.Segmented)
                 and [value for value, _ in x.options] == list(choices.PICTURE_SHAPES))
    shape.focus_force()
    wait_out(app, 0.1)
    shape.event_generate("<End>")
    wait_out(app, 0.3)
    if app.words("screen.bars") in labels(app) or app.state.values["bars"] != "blur":
        problems.append("%s_screen-bars: filling the screen left the bars' row, or forgot its choice" % tag)
    app.changed("picture_shape", choices.PICTURE_SHAPE_DEFAULT)
    app.changed("bars", choices.BARS_DEFAULT)
    # ---- the picture's tone: the Color card's four sliders by the keyboard, up, up by a tenth, all the way down and
    # down by a tenth, each kept; then all neutral again for the screens after this one
    app.go("screen")
    settle(app)
    low, high = choices.TONE_RANGE
    tones = [x for x in widgets_of(app.root) if isinstance(x, widgets.Slider) and (x.low, x.high) == (low, high)]
    if len(tones) != len(choices.TONES):
        problems.append("%s_screen-color: %d sliders from %d to %d" % (tag, len(tones), low, high))
    for slider, keys in zip(tones, (("<Right>",) * 12, ("<Prior>",), ("<Home>",), ("<Next>",))):
        slider.canvas.focus_force()
        wait_out(app, 0.05)
        for key in keys:
            slider.canvas.event_generate(key)
            wait_out(app, 0.02)
    kept = [app.state.values[name] for name in choices.TONES]
    if kept != [12, 10, low, -10]:
        problems.append("%s_screen-color: the sliders kept %r" % (tag, kept))
    if tones:
        app.body.show(tones[-1], margin=app.ui.px(16), below=app.ui.px(48))
    wait_out(app, 0.2)
    shot(app, args.out, tag + "_screen-color")
    measure(app, tag + "_screen-color", problems)
    for name in choices.TONES:
        app.changed(name, 0)
    # ---- the keyboard: a switch and a button take the focus (their rings); Space flips the switch, and back
    app.go("screen")
    settle(app)
    switch = [x for x in widgets_of(app.root) if isinstance(x, widgets.Toggle) and x.winfo_ismapped()][0]
    before = switch.value
    switch.focus_force()
    app.body.show(switch, margin=app.ui.px(48), below=app.ui.px(48))
    wait_out(app, 0.2)
    shot(app, args.out, tag + "_focus-switch")
    measure(app, tag + "_focus-switch", problems)
    switch.event_generate("<space>")
    wait_out(app, 0.2)
    # The keyboard as a person follows it: a switch whose card is made again (a row that says otherwise) is the new
    # card's switch at the same place, with the focus on it.
    switch = app.root.focus_get()
    if not isinstance(switch, widgets.Toggle) or switch.value == before:
        problems.append("keyboard: Space did not flip the focused switch (the focus on %r)" % (switch,))
    else:
        switch.event_generate("<space>")
        wait_out(app, 0.2)
    # A page with buttons (Screen has none; the column's foot has a link and PLAY): HELP's tools.
    app.go("help")
    settle(app)
    pressable = [x for x in widgets_of(app.root) if isinstance(x, widgets.Button) and x.winfo_ismapped()
                 and str(x).startswith(str(app.body.inner) + ".")]
    # The page's last key reached by Tab from the one before it, as a person reaches it: the page scrolls the least
    # that shows it (the ring was under the window's foot, out of sight).
    pressable[-2].focus_force()
    wait_out(app, 0.1)
    pressable[-2].event_generate("<Tab>")
    wait_out(app, 0.3)
    shot(app, args.out, tag + "_focus-button")
    measure(app, tag + "_focus-button", problems)
    reached = app.root.focus_get()
    if reached is not pressable[-1] or not pressable[-1].focused:
        problems.append("keyboard: Tab did not bring the keyboard to the page's last button (%r)" % (reached,))
    else:
        area = app.body.canvas
        if not (area.winfo_rooty() <= reached.winfo_rooty()
                and reached.winfo_rooty() + reached.winfo_height() <= area.winfo_rooty() + area.winfo_height()):
            problems.append("keyboard: the button Tab reached is out of sight (the page did not scroll to it)")
    app.root.focus_force()
    # ---- the dialogs, opened from their pages
    app.root.geometry("%dx%d+0+0" % (w, h))
    settle(app)
    dialogs_check(app, args.out, tag, problems)
    repair_check(app, args.out, tag, problems)
    remove_check(app, args.out, tag, made, problems)
    damaged_database_check(app, args.out, tag, problems)
    help_links_check(app, args.out, tag, problems)
    failed_action_check(app, args.out, tag, problems)
    song_list_check(app, args.out, tag, problems)
    if args.resize:
        # Last of the window's checks: a window that never settles would hold every check after it.
        resize_check(app, args.out, tag, problems)
    # Jobs the window still has waiting would fire into the next window's event loop once it is gone.
    for job in app.root.tk.splitlist(app.root.tk.call("after", "info")):
        app.root.after_cancel(job)
    app.root.destroy()
    standalone_check(args.out, tag, args.lang, problems)
    stopped_check(args.out, tag, args.lang, problems)
    # The installer speaks the launcher's language (the one this run saved), as the OpenDMTQ PC client's does.
    installer_check(args.out, tag, problems)
    finish(args.out, tag, problems)


def finish(out, tag, problems):
    """Write the problems down, say how many screens and problems there were, and end with 1 when there are any."""
    if not RAILS and len(SHOTS) > 1:
        # A run that met no menu column measured nothing of it (the line below says so too).
        problems.append("%s: no menu column was measured against its foot" % tag)
    if not LISTS and len(SHOTS) > 20 and not os.environ.get("OPENDMT3_SHOTS_ONLY"):
        # Pages with drop-downs were shown, so a run that opened none measured nothing of them.
        problems.append("%s: no drop-down list was opened" % tag)
    with open(os.path.join(out, "problems-%s.txt" % tag), "w", encoding="utf-8") as f:
        f.write("\n".join(problems) + ("\n" if problems else ""))
    if RESIZES:
        # The widths the resize check drew, counted the same way (a line of its own: the next one is read by the
        # runners as it is).
        print("%s: %d resizes over %d pages" % (tag, len(RESIZES), len({page for page, _ in RESIZES})))
    # What the check for content hidden with no way to scroll to it looked at, and the PLAY pages held to the
    # launcher's own size, counted the same way.
    print("%s: %d widgets looked at for hidden content over %d screens, %d PLAY pages held to the launcher's own size"
          % (tag, sum(HIDDEN_LOOKS), len(HIDDEN_LOOKS), len(FITS)))
    # The screens whose menu column was measured against its foot: none would mean the check met no column at all.
    print("%s: %d screens' menu columns measured against their foot" % (tag, len(RAILS)))
    # The boxes' room, the lit main actions and the opened drop-downs, counted the same way.
    print("%s: %d screens measured for their boxes' room and their lit main actions, %d drop-down lists opened"
          % (tag, len(SPACED), len(LISTS)))
    # Counted, not worked out: a screen that was skipped must show in the number.
    print("%s: %d screens, %d problems" % (tag, len(SHOTS), len(problems)))
    for p in problems:
        print("  " + p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
