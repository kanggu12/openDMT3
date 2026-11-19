"""The smooth line's pictures read back (native/cardreader/smooth.c, OPENDMT3_SMOOTH_WATCH: a row each picture
presented, the game's own frame k 0 and each sub-frame k 1 on) beside the score's own frames (line.c,
OPENDMT3_LINE_WATCH).

    python3 tests/e2e/windows/gpu/smooth.py SMOOTH_CSV LINE_CSV [HEIGHT]

Says, over the pictures presented while a score played: the sub-frames a second; a sub-frame's time on the
processor (from its start to its picture drawn through the chain, before its wait) and on the GPU (between its two
timestamps), their median and slowest 1 %; and where each sub-frame put the line against the score's own frames:
the count it showed less the count the game's own frames give at its refresh (the frames' count, not in whole ticks,
at each of their updates, the line between two of them), in ticks and in screen pixels at HEIGHT lines (2160 unless
given: 4K), the largest and the 99th percentile. A sub-frame whose two frames have different tempos (a tempo change
between them) is counted apart, its error said beside.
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
    # Where each sub-frame put the line, against the score's own frames on either side of its refresh.
    errors, at_change = [], []
    j = 0
    for r in subs:
        due = number(r, "due", int)
        while j + 1 < len(own) and own[j + 1][0] < due:
            j += 1
        if j + 1 >= len(own) or own[j][0] > due:
            continue
        (q0, c0, p0, rows, width), (q1, c1, p1, _, _) = own[j], own[j + 1]
        truth = c0 + (c1 - c0) * (due - q0) / float(q1 - q0)
        # Its count shown: the frame's own count shown and the line's move as smooth.c wrote them.
        count = number(r, "count")
        error_ticks = count - truth
        # In screen pixels at HEIGHT lines: the game's 768 lines scaled, a tick the row's pixels over its ticks.
        px = error_ticks * (width / rows) * (height / 768.0)
        (at_change if p0 != p1 else errors).append((abs(px), error_ticks))
    if errors:
        worst = max(e[0] for e in errors)
        print("  the line against the score's own frames at %d lines: largest %.2f px, 99th percentile %.2f px, "
              "median %.2f px (%d sub-frames)" % (height, worst, percentile([e[0] for e in errors], 99),
                                                  statistics.median([e[0] for e in errors]), len(errors)))
    if at_change:
        print("  across a tempo change: %d sub-frames, largest %.2f px" % (len(at_change),
                                                                         max(e[0] for e in at_change)))
    else:
        print("  across a tempo change: none in this run")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
