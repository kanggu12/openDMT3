"""One of the game's own pictures twice as large (tests/e2e/windows/render.sh, native/cardreader/textures.c):
render_probe.exe's frames with the picture drawn so that a texel of the larger one is a pixel.

    python3 textures_probe.py DUMP_DIR

The picture is made here from the same sums as the program's, and enlarged by the network's own (its weights read from
third_party/anime4k/anime4k_x2_s.hlsl) with what the layer does to it: the network's part added to the picture read
bilinearly, held to the nine texels around. Passes when the colours and the alpha in the frames are that picture within
three levels, also after the game filled its texture again, let go of it and made another, and after a device reset; when
a page of letters is empty at first and has the letter written into it later (the picture's alpha), enlarged the same way;
when the game's own are drawn when it is told to, read bilinearly; and when the picture drawn at half its size is the same
either way (it is read from the game's own there). Plain Python, 24-bit BMP files only (picture.py's reader).
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from picture import bmp  # noqa: E402

# The picture's size, and where the program draws it on the 1800 x 1080 picture: its colours and its alpha, two of the
# screen's pixels a texel, and its colours at half its size; the letter's alpha below the picture's.
SIZE = 48
COLOURS, ALPHA, SMALL, TOP, LETTER = 1000, 1120, 1240, 100, 220
SHADERS = os.path.join(HERE, "..", "..", "..", "..", "native", "cardreader", "third_party", "anime4k", "anime4k_x2_s.hlsl")


def texel(x, y, which):
    """render_probe.c's fill_picture: red, green, blue and alpha of 0 to 1."""
    r = (2 * x - SIZE + 1) ** 2 + (2 * y - SIZE + 1) ** 2
    line = 3 * x - 2 * y
    alpha = 255 if r < 1600 else 128 if r < 1800 else 0
    red, green, blue = 250 if 8 < line < 20 else 40, 200 if r < 700 else 90, x * 5 & 255
    return [c / 255.0 for c in ((blue, red, green, alpha) if which else (red, green, blue, alpha))]


def layers():
    """The network's four layers: each its bias and its terms (which of the nine texels, the half of it taken, weights)."""
    text, out = open(SHADERS, encoding="utf-8").read(), []
    for k in range(4):
        body = re.search(r"float4 ps_a4k_%d\(.*?\n\}" % k, text, re.S).group(0)
        bias = [float(v) for v in re.search(r"float4 r = float4\((.*?)\)", body).group(1).split(",")]
        at = [(int(float(a)), int(float(b))) for a, b in re.findall(r"p \+ float2\((-?[\d.]+), (-?[\d.]+)\)", body)]
        terms = []
        for what, weights in re.findall(r"r \+= mul\((.*?), float4x4\((.*?)\)\);", body, re.S):
            half = -1 if "max(-" in what else 1 if "max(" in what else 0
            w = [float(v) for v in weights.split(",")]
            terms.append((at[int(re.search(r"t(\d)", what).group(1))], half, [w[i:i + 4] for i in range(0, 16, 4)]))
        out.append((bias, terms))
    return out


def network(planes, net):
    """What the network makes of a picture (rows of red, green, blue triples): its part for twice the size. The picture's
    last column and row go on for four texels past it, as they do on the card, where each layer is drawn past the edge the
    next one reads."""
    n, past = SIZE + 4, list(range(SIZE)) + [SIZE - 1] * 4
    now = [[list(planes[y][x]) + [0.0] for x in past] for y in past]
    for bias, terms in net:
        after = []
        for y in range(n):
            row = []
            for x in range(n):
                r = list(bias)
                for (dx, dy), half, w in terms:
                    t = now[min(max(y + dy, 0), n - 1)][min(max(x + dx, 0), n - 1)]
                    for i in range(4):
                        v = t[i] if not half else max(half * t[i], 0.0)
                        if v:
                            wi = w[i]
                            r[0] += v * wi[0]
                            r[1] += v * wi[1]
                            r[2] += v * wi[2]
                            r[3] += v * wi[3]
                row.append(r)
            after.append(row)
        now = after
    return [[now[y // 2][x // 2][2 * (y & 1) + (x & 1)] for x in range(2 * SIZE)] for y in range(2 * SIZE)]


def bilinear(a, x, y, c):
    """The picture's channel c at the place (x, y) in texels, read as a linear filter does, held at its edges."""
    x, y = x - 0.5, y - 0.5
    i, j = int(x // 1), int(y // 1)
    fx, fy = x - i, y - j

    def at(p, q):
        return a[min(max(q, 0), SIZE - 1)][min(max(p, 0), SIZE - 1)][c]
    return ((at(i, j) * (1 - fx) + at(i + 1, j) * fx) * (1 - fy) + (at(i, j + 1) * (1 - fx) + at(i + 1, j + 1) * fx) * fy)


def larger(which, net):
    """The larger picture the layer makes: rows of red, green, blue, alpha, 0 to 255."""
    a = [[texel(x, y, which) for x in range(SIZE)] for y in range(SIZE)]
    light = network([[t[:3] for t in row] for row in a], net)
    alpha = network([[[t[3]] * 3 for t in row] for row in a], net)
    out = []
    for y in range(2 * SIZE):
        row = []
        for x in range(2 * SIZE):
            i, j = x // 2, y // 2
            around = [a[min(max(j + q, 0), SIZE - 1)][min(max(i + p, 0), SIZE - 1)] for q in (-1, 0, 1) for p in (-1, 0, 1)]
            t = []
            for c in range(4):
                v = bilinear(a, (x + 0.5) / 2, (y + 0.5) / 2, c) + (alpha if c == 3 else light)[y][x]
                held = [p[c] for p in around]
                t.append(255 * min(max(v, min(held)), max(held)))
            row.append(t)
        out.append(row)
    return out


def own(which):
    """The game's own at twice its size, read bilinearly."""
    a = [[texel(x, y, which) for x in range(SIZE)] for y in range(SIZE)]
    return [[[255 * bilinear(a, (x + 0.5) / 2, (y + 0.5) / 2, c) for c in range(4)] for x in range(2 * SIZE)]
            for y in range(2 * SIZE)]


def apart(frame, want):
    """The most levels a pixel of the two drawings is from the wanted picture's colours and alpha."""
    worst = 0.0
    for y in range(2 * SIZE):
        line = frame[2][TOP + y]
        for x in range(2 * SIZE):
            b, g, r = line[3 * (COLOURS + x):3 * (COLOURS + x) + 3]
            t = want[y][x]
            worst = max(worst, abs(r - t[0]), abs(g - t[1]), abs(b - t[2]),
                        abs(line[3 * (ALPHA + x) + 1] - t[3]))
    return worst


def main(dump):
    net, ok = layers(), True
    pictures = {0: larger(0, net), 1: larger(1, net)}
    for name, which, words in (("picture-2x", 0, "twice as large"), ("again-2x", 1, "filled again"),
                               ("new-2x", 0, "another made after it went"), ("after-2x", 1, "after a reset")):
        path = os.path.join(dump, name + "-src.bmp")
        d = apart(bmp(path), pictures[which]) if os.path.exists(path) else 999
        ok = ok and d <= 3
        print("  the game's picture, %s: at most %.1f levels from the network's%s" % (words, d, "" if d <= 3 else ": WRONG"))
    # The letters' page: nothing in it at first, then the letter, whose alpha is the picture's.
    empty, full = [bmp(os.path.join(dump, n + "-src.bmp"))[2] for n in ("picture-2x", "again-2x")]
    left = max(max(empty[LETTER + y][3 * ALPHA:3 * (ALPHA + 2 * SIZE)]) for y in range(2 * SIZE))
    d = max(abs(full[LETTER + y][3 * (ALPHA + x) + 1] - pictures[0][y][x][3]) for y in range(2 * SIZE) for x in range(2 * SIZE))
    ok = ok and left == 0 and d <= 3
    print("  a page of letters: empty, at most %d levels; a letter written into it: at most %.1f levels from the network's%s"
          % (left, d, "" if left == 0 and d <= 3 else ": WRONG"))
    two, one = [bmp(os.path.join(dump, n + "-src.bmp")) for n in ("picture-2x", "picture-own")]
    d = apart(one, own(0))
    far = apart(one, pictures[0])
    print("  its own when told to: at most %.1f levels from it read bilinearly, the larger one up to %.0f from that" % (d, far))
    small = max(abs(a - b) for y in range(TOP, TOP + SIZE // 2)
                for a, b in zip(two[2][y][3 * SMALL:3 * (SMALL + SIZE // 2)], one[2][y][3 * SMALL:3 * (SMALL + SIZE // 2)]))
    print("  at half its size: at most %d levels between the two" % small)
    return 0 if ok and d <= 3 and far > 30 and small <= 2 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
