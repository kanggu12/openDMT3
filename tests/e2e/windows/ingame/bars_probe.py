"""The bars beside the picture with the game's own picture blurred in them (tests/e2e/windows/render.sh): render_probe.exe's
frame dumped as the window shows it with the bars dark (bars-dark) and, some frames apart, blurred (bars-one, bars-two).

    python3 bars_probe.py DUMP_DIR

Passes when the picture between the bars is byte for byte the same in all three; the blurred bars are the same in both of
theirs (a picture that stands still has bars that do: nothing of them flickers); and, at places all down both bars, they
are the game's picture enlarged to the window's width, blurred over 48 of the game's pixels, with three tenths of its
light, within five levels (a Gaussian worked out here on the frame as the game drew it; the chain's is made in three steps
of reads). Plain Python, 24-bit BMP files only (picture.py's reader).
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from picture import GAME_H, GAME_W, bmp  # noqa: E402

# The light the bars have of the picture's (native/cardreader/postmath.h BARS_LIGHT), and the width of the blur: the chain's
# own, with what its enlarging from 40x24 adds (a cubic B-spline over texels of 32 of the game's pixels).
LIGHT, SIGMA = 0.3, math.sqrt(48 ** 2 + 32 ** 2 / 3)


def blurred(frame, x, y, every=12):
    """The frame's picture (any size) blurred at the place (x, y) of the game's own pixels, held to its edges."""
    w, h, rows = frame
    reach = int(2.5 * SIGMA / every)
    weight = [math.exp(-(k * every) ** 2 / (2 * SIGMA * SIGMA)) for k in range(-reach, reach + 1)]
    sums, total = [0.0, 0.0, 0.0], 0.0
    for j, wy in enumerate(weight):
        row = rows[min(max(int((y + (j - reach) * every) * h / GAME_H), 0), h - 1)]
        for i, wx in enumerate(weight):
            at = 3 * min(max(int((x + (i - reach) * every) * w / GAME_W), 0), w - 1)
            k = wx * wy
            total += k
            for c in range(3):
                sums[c] += k * row[at + c]
    return [s / total for s in sums]


def main(dump):
    paths = [os.path.join(dump, "bars-%s.bmp" % name) for name in ("dark-out", "one-out", "two-out", "one-src")]
    if not all(os.path.exists(p) for p in paths):
        print("  the chain did not write the bars' frames")
        return 1
    dark, one, two, src = [bmp(p) for p in paths]
    w, h = one[:2]
    # The picture's width at the window's height (a window wider than the game's shape), in its middle.
    wide = round(h * GAME_W / GAME_H)
    left = (w - wide) // 2
    between = all(a[3 * left:3 * (left + wide)] == b[3 * left:3 * (left + wide)] == c[3 * left:3 * (left + wide)]
                  for a, b, c in zip(dark[2], one[2], two[2]))
    still = one[2] == two[2]
    # Places down both bars, each against the picture as wide as the window, its middle the window's.
    worst, most = 0.0, 0
    for x in (3, left // 2, left - 4, w - left + 3, w - left // 2, w - 4):
        for y in range(h // 24, h, h // 12):
            at = ((x + 0.5 - w / 2) * GAME_W / w + GAME_W / 2, (y + 0.5 - h / 2) * GAME_W / w + GAME_H / 2)
            want = [LIGHT * c for c in blurred(src, *at)]
            shown = one[2][y][3 * x:3 * x + 3]
            worst = max(worst, max(abs(a - b) for a, b in zip(want, shown)))
            most = max(most, max(shown))
    print("  the bars at %dx%d: at most %.1f levels from the picture blurred, up to %d of 255; the same in two frames: %s; "
          "the picture between them as it was: %s" % (w, h, worst, most, "yes" if still else "no",
                                                      "yes" if between else "no"))
    return 0 if between and still and worst <= 5 and 20 < most <= LIGHT * 255 + 1 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
