"""The picture's tone as the chain puts it on (tests/e2e/windows/render.sh): render_probe.exe's frame through every upscale
filter, as it is and with the tone, each dumped as the window shows it.

    python3 tone_probe.py DUMP_DIR BRIGHTNESS CONTRAST SATURATION GAMMA

Passes when, for each filter, every pixel of the toned frame's picture is the plain one's with the tone's sums on it (the
ones native/cardreader/postmath.c works out, written here again), within two levels: the plain frame is already rounded
to 256 levels where the chain puts the tone on a picture that is not. And when the bars beside the picture are the same in
both: they are not the game's picture. Plain Python, 24-bit BMP files only (picture.py's reader).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from picture import bmp  # noqa: E402

FILTERS = ("off", "smooth", "fsr1", "nis", "anime4k")
# The game's shape, and Rec. 709's weights of a colour's own grey.
SHAPE = 1280 / 768
LUMA = (0.2126, 0.7152, 0.0722)


def toned(rgb, brightness, contrast, saturation, gamma):
    """A colour of 0 to 255 with the tone on it: the light's share, the distance from the middle grey, the middle tones,
    the distance from its own grey."""
    out = []
    for level in rgb:
        x = (level / 255 * (1 + brightness / 100) - 0.5) * (1 + contrast / 100) + 0.5
        out.append(min(max(x, 0), 1) ** (2 ** (-gamma / 50)))
    grey = sum(x * k for x, k in zip(out, LUMA))
    return [255 * min(max(grey + (x - grey) * (1 + saturation / 50), 0), 1) for x in out]


def main(dump, *tone):
    ok = True
    # A frame holds few colours many times over: each worked out once.
    known = {}
    for name in FILTERS:
        paths = [os.path.join(dump, "%s-%s-out.bmp" % (name, kind)) for kind in ("plain", "toned")]
        if not all(os.path.exists(p) for p in paths):
            print("  %s: the chain did not write its two frames" % name)
            ok = False
            continue
        (w, h, plain), (tw, th, with_tone) = bmp(paths[0]), bmp(paths[1])
        # The picture's width at the window's height (a window wider than the game's shape), in its middle.
        wide = round(h * SHAPE)
        left = (w - wide) // 2
        worst, changed, bars = 0.0, 0, 0
        for y in range(0, h, 3):
            a, b = plain[y], with_tone[y]
            for x in range(left + 1, left + wide - 1, 3):
                # The rows hold blue, green, red.
                now, was = (b[3 * x + 2], b[3 * x + 1], b[3 * x]), (a[3 * x + 2], a[3 * x + 1], a[3 * x])
                if was not in known:
                    known[was] = toned(was, *tone)
                worst = max(worst, max(abs(p - q) for p, q in zip(known[was], now)))
                changed += now != was
            # The bars: byte for byte.
            bars += a[:3 * (left - 1)] != b[:3 * (left - 1)] or a[3 * (left + wide + 1):] != b[3 * (left + wide + 1):]
        good = (tw, th) == (w, h) and worst <= 2 and changed > 1000 and not bars
        print("  %s at %dx%d: %s; at most %.2f levels from the tone's sums, %d of the pixels looked at moved, the bars %s"
              % (name, w, h, "as it should be" if good else "NOT as it should be", worst, changed,
                 "as they were" if not bars else "changed on %d rows" % bars))
        ok = ok and good
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], *[int(x) for x in sys.argv[2:6]]))
