"""The smooth line's strip (native/cardreader/hooks.c, OPENDMT3_SMOOTH_STRIP: six of the game's frames in a row, each
frame's own picture and its sub-frames' for every refresh before its next, strip-FRAME-K.bmp) put together: from each
picture, in the order of their refreshes, the band of the judgement line's row the line is in, one under the other, so
the line's steps from picture to picture are seen side by side; each band has a mark at its left, white for the game's
own frame and grey for a sub-frame. Says too where the line is in each picture (the middle of its white core across
the band, in the picture's pixels) and its step from the picture before, and the steps' median into a sub-frame and
into the game's own frame: with the line moving evenly, one refresh's step each.

    python3 tests/e2e/windows/gpu/strip.py STRIP_DIR OUT_PNG [BAND]

BAND is the band's height in the picture's pixels (48 unless given). The row is the one whose band changes most from
the first picture to the last (where the line moved).
"""
import os
import re
import statistics
import sys

from PIL import Image, ImageChops, ImageDraw, ImageStat


def main(argv):
    folder, out = argv[0], argv[1]
    band = int(argv[2]) if len(argv) > 2 else 48
    names = sorted(n for n in os.listdir(folder) if re.match(r"strip-\d+-\d+\.bmp$", n))
    if not names:
        print("  no strip pictures in %s" % folder)
        return 1
    pictures = [Image.open(os.path.join(folder, n)).convert("RGB") for n in names]
    w, h = pictures[0].size
    # The game's 5:3 picture in the middle of the screen, its rows' middles at the game's y 241 and 595 of 768.
    pw = min(w, h * 5 // 3)
    middles = [int(h * 241 / 768.0), int(h * 595 / 768.0)]
    # The row the line is in: the band that differs most between the first and the last picture.
    def band_box(y):
        return ((w - pw) // 2, y - band // 2, (w + pw) // 2, y + band // 2)
    change = [sum(ImageStat.Stat(ImageChops.difference(pictures[0].crop(band_box(y)),
                                                       pictures[-1].crop(band_box(y)))).mean) for y in middles]
    y = middles[0] if change[0] >= change[1] else middles[1]
    strip = Image.new("RGB", (pw + 12, band * len(pictures)), (0, 0, 0))
    draw = ImageDraw.Draw(strip)
    for i, (name, picture) in enumerate(zip(names, pictures)):
        strip.paste(picture.crop(band_box(y)), (12, i * band))
        # The mark: white for the game's own frame (K 0), grey for a sub-frame.
        own = name.endswith("-0.bmp")
        draw.rectangle((0, i * band + 2, 8, (i + 1) * band - 3), fill=(255, 255, 255) if own else (110, 110, 110))
    strip.save(out)
    print("  %d pictures, the band of the row at y %d of %d, into %s" % (len(pictures), y, h, out))
    # Where the line is in each: its white core (every channel past half, weighted by the least of the three, so a
    # pixel half in counts half) across the band's rows, its middle.
    into_sub, into_own, before = [], [], None
    for name, picture in zip(names, pictures):
        left, top, right, bottom = band_box(y)
        weight = moment = 0.0
        for row in range(top, bottom):
            for x in range(left, right):
                least = min(picture.getpixel((x, row)))
                if least > 128:
                    weight += least - 128
                    moment += (least - 128) * x
        at = moment / weight if weight else None
        step = at - before if at is not None and before is not None else None
        print("    %s  the line at %s  step %s" % (name[6:-4], "%.1f" % at if at is not None else "-",
                                                    "%+.1f" % step if step is not None else "-"))
        if step is not None:
            (into_own if name.endswith("-0.bmp") else into_sub).append(abs(step))
        before = at
    if into_sub and into_own:
        print("  steps: into a sub-frame %.1f px at the median (%d), into the game's own frame %.1f px (%d)" % (
            statistics.median(into_sub), len(into_sub), statistics.median(into_own), len(into_own)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
