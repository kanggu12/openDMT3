"""The smooth line's pictures read back (native/cardreader/smooth.c, OPENDMT3_SMOOTH_WATCH: a row each picture
presented, the game's own frame k 0 and each sub-frame k 1 on) beside the score's own frames (line.c,
OPENDMT3_LINE_WATCH).

    python3 tests/e2e/windows/gpu/smooth.py SMOOTH_CSV LINE_CSV [HEIGHT]

Says, over the pictures presented while a score played: the sub-frames a second; a sub-frame's time on the
processor (from its start to its picture drawn through the chain, before its wait) and on the GPU (between its two
timestamps), their median and slowest 1 %; and where each sub-frame put the line against the game's own frames as
they were presented (each shows the score as of its update): the count it showed less the line through the two
frames' counts at their presents, in screen pixels at HEIGHT lines (2160 unless given: 4K), the largest, the 99th
percentile and the median. A sub-frame whose two frames have different tempos (a tempo change between them) is
counted apart, its error said beside.
"""
import csv
import statistics
import sys


def number(row, key, kind=float):
    """A row's value, or None when empty or missing."""
    value = row.get(key)
    if value in (None, ""):
        return None
    try:
        return kind(value)
    except ValueError:
        return None


def percentile(values, p):
    """The p-th percentile (nearest rank) of a list, None for none."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, int(round(p / 100.0 * len(ordered))) - 1))]


def frames(line_csv):
    """The score's own frames: (counter at its update, the count shown not in whole ticks, ms a tick, ticks a row,
    the row's width), in the order they came."""
    out = []
    for r in csv.DictReader(open(line_csv)):
        if r.get("updated") != "1" or r.get("playing") != "1":
            continue
        adv, tick = number(r, "adv_qpc", int), number(r, "tick", int)
        rem, per = number(r, "rem"), number(r, "ms_per_tick")
        shown = number(r, "shown", int)
        rows, width = number(r, "row_ticks", int), number(r, "width")
        if None in (adv, tick, rem, per, rows, width) or per <= 0:
            continue
        if shown is None:
            shown = tick
        # The count at the update, not in whole ticks: the tick it is in and how far into the next (smooth.c's sum).
        each = per * 10000.0
        out.append((adv, shown + 1.0 - rem / each, per, rows, width))
    return out


def main(argv):
    smooth_csv, line_csv = argv[0], argv[1]
    height = float(argv[2]) if len(argv) > 2 else 2160.0
    own = frames(line_csv)
    pictures = list(csv.DictReader(open(smooth_csv)))
    subs = [r for r in pictures if number(r, "k", int) and number(r, "k", int) > 0]
    if not pictures or not own:
        print("  nothing to read (%d pictures, %d frames of the score's own)" % (len(pictures), len(own)))
        return 1
    freq = number(pictures[0], "qpc_freq", int)
    first, last = number(pictures[0], "due", int), number(pictures[-1], "due", int)
    seconds = (last - first) / float(freq) if freq and last > first else 0
    cpu = [(number(r, "drawn", int) - number(r, "start", int)) * 1000.0 / freq for r in subs]
    gpu = [number(r, "gpu_us") / 1000.0 for r in subs if number(r, "gpu_us") is not None and number(r, "gpu_us") >= 0]
    print("  %d pictures over %.1f s: %d sub-frames, %.1f a second" % (len(pictures), seconds, len(subs),
                                                                      len(subs) / seconds if seconds else 0))
    if cpu:
        print("  a sub-frame on the processor: median %.2f ms, slowest 1 %% %.2f ms" % (statistics.median(cpu),
                                                                                    percentile(cpu, 99)))
    if gpu:
        print("  a sub-frame on the GPU: median %.3f ms, slowest 1 %% %.3f ms (%d timed)" % (
            statistics.median(gpu), percentile(gpu, 99), len(gpu)))
    # Where each sub-frame put the line: on the game's own frames' timeline as they were presented (each frame shows
    # the score as of its update, presented a lead later), the line through two frames' own pictures at their
    # presents; a sub-frame between them should lie on it.
    anchors = [(number(r, "due", int), number(r, "count"), number(r, "ms_per_tick"), number(r, "row_ticks", int),
                number(r, "width"), number(r, "frame", int)) for r in pictures if number(r, "k", int) == 0]
    anchors = [a for a in anchors if a[2] and a[2] > 0 and a[3] and a[4]]
    errors, at_change = [], []
    j = 0
    for r in subs:
        due = number(r, "due", int)
        while j + 1 < len(anchors) and anchors[j + 1][0] < due:
            j += 1
        if j + 1 >= len(anchors) or anchors[j][0] > due:
            continue
        (d0, c0, p0, rows, width, f0), (d1, c1, p1, _, _, _) = anchors[j], anchors[j + 1]
        if d1 <= d0:
            continue
        truth = c0 + (c1 - c0) * (due - d0) / float(d1 - d0)
        error_ticks = number(r, "count") - truth
        px = error_ticks * (width / rows) * (height / 768.0)
        (at_change if p0 != p1 else errors).append(abs(px))
    if errors:
        print("  the line against the game's own frames as presented, at %d lines: largest %.2f px, 99th percentile "
              "%.2f px, median %.2f px (%d sub-frames)" % (height, max(errors), percentile(errors, 99),
                                                           statistics.median(errors), len(errors)))
    if at_change:
        print("  across a tempo change: %d sub-frames, largest %.2f px" % (len(at_change), max(at_change)))
    else:
        print("  across a tempo change: none in this run")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
