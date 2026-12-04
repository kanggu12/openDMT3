"""The smooth line's pictures read back (native/cardreader/smooth.c, OPENDMT3_SMOOTH_WATCH: a row each picture
presented, the game's own frame k 0 and each sub-frame k 1 on) beside the score's own frames (line.c,
OPENDMT3_LINE_WATCH).

    python3 tests/e2e/windows/gpu/smooth.py SMOOTH_CSV LINE_CSV [HEIGHT] [REFRESH]

Says, over the pictures presented while a score played: the sub-frames a second; a sub-frame's time on the
processor (from its start to its picture drawn through the chain, before its wait) and on the GPU (between its two
timestamps), their median and slowest 1 %; and where each sub-frame put the line against the game's own frames as
they were presented (each shows the score as of its update): the count it showed less the line through the two
frames' counts at their presents, in screen pixels at HEIGHT lines (2160 unless given: 4K), the largest, the 99th
percentile and the median. A sub-frame whose two frames have different tempos (a tempo change between them) is
counted apart, its error said beside. Then every frame's sub-frames at REFRESH Hz (240 unless given) as smooth.c places
them from the frame's own state, drawn or not, measured the same way (a tempo change, which a sub-frame drawn seldom
falls on, measured at each one), and that model against the sub-frames drawn.
"""
import csv
import math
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
    refresh = float(argv[3]) if len(argv) > 3 else 240.0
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
        (d0, c0, p0, rows, width, _), (d1, c1, p1, _, _, _) = anchors[j], anchors[j + 1]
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
    model(pictures, line_csv, height, refresh)
    return 0


def count_at(tick, rem, first, each, passed):
    """linemath.c score_count_at: the count `passed` (100 ns units) after an update that left `rem` to its next tick,
    the tick under way `first` long and the ticks after it `each`; never past the whole ticks' count plus less than
    one."""
    left = rem - passed
    count = tick + 1.0 - left / (first if left > 0 else each)
    whole = tick if left > 0 else tick + 1 + int(-left // each)
    return min(max(count, float(whole)), whole + 1.0 - 1e-12)


def model(pictures, line_csv, height, refresh):
    """Every frame's sub-frames as smooth.c places them, from the frame's own state a refresh further each from its
    present (whether or not there was room to draw them), against the line through the game's own frames as presented:
    so a tempo change, which a sub-frame drawn seldom falls on, is measured at each one. Its count: the frame's count
    shown and the time since its present at the frame's own tempo (smooth.c smooth_move, with no audio offset). Frames
    on time only (presented a period apart within half a refresh, updated less than two periods apart: not a stall or
    a score's first frame); at most the refreshes a period holds less one. The tick under way after a tempo change
    keeps the length it began with, as the game counts it (smooth.c from this file's version on). Said beside: the model against the
    sub-frames drawn, at their refreshes; and how old each frame's reading of the score's clock was at its update (the
    interrupt time from Windows' shared page, which Wine keeps in steps of about 16 ms and Windows of a millisecond
    once a program asks for its finer timer, as the client does) with the same sub-frames placed from each frame's
    count at its update's own time."""
    freq = number(pictures[0], "qpc_freq", int)
    present = {number(r, "frame", int): number(r, "due", int) for r in pictures if number(r, "k", int) == 0}
    state = {}
    for r in csv.DictReader(open(line_csv)):
        if r.get("updated") != "1" or r.get("playing") != "1":
            continue
        frame, tick, rem = number(r, "frame", int), number(r, "tick", int), number(r, "rem")
        per, rows, width = number(r, "ms_per_tick"), number(r, "row_ticks", int), number(r, "width")
        clock, adv = number(r, "clock", int), number(r, "adv_qpc", int)
        if None in (frame, tick, rem, per, rows, width, clock, adv) or per <= 0 or not rows:
            continue
        shown_tick = number(r, "shown", int)
        state[frame] = (tick if shown_tick is None else shown_tick, rem, per * 10000.0, rows, width, clock, adv, tick)
    # The tick under way at the last update's tempo where this update reached a change of it (smooth.c take_score).
    first = {}
    for frame in state:
        before = state.get(frame - 1)
        first[frame] = before[2] if before and before[2] != state[frame][2] and state[frame][7] >= before[7] else \
            state[frame][2]
    if not freq or not state:
        print("  the model: nothing to place")
        return
    # A refresh and a period in counter ticks; 100 ns units (the score's clock's) a counter tick.
    period, frame_period = freq / float(refresh), freq / 60.0
    units = 10000000.0 / freq
    most = max(1, int(round(refresh / 60.0)) - 1)
    # The count each frame drew its own line at: between the ticks (place.c), or at the whole one it shows.
    own = {number(r, "frame", int): number(r, "count") for r in pictures if number(r, "k", int) == 0}
    between = any(abs(count - round(count)) > 1e-3 for count in own.values())
    errors, at_change, fresh, ages, changes, off_time = [], [], [], [], 0, 0
    for frame in sorted(state):
        nxt = frame + 1
        if nxt not in state or frame not in present or nxt not in present:
            continue
        (s0, rem0, each0, rows, width, clock0, adv0, _), (s1, rem1, each1, _, _, clock1, adv1, _) = state[frame], \
            state[nxt]
        first0, first1 = first[frame], first[nxt]
        p0, p1 = present[frame], present[nxt]
        # Not on time (a stall, a frame left unshown, a score's first frame): counted apart.
        if abs((p1 - p0) - frame_period) > period / 2 or adv1 - adv0 > 2 * frame_period:
            off_time += 1
            continue
        # The two frames' counts at their updates, not in whole ticks; and at their updates' own times (the clock's
        # reading as old as it was taken out).
        c0, c1 = count_at(s0, rem0, first0, each0, 0.0), count_at(s1, rem1, first1, each1, 0.0)
        age0, age1 = adv0 * units - clock0, adv1 * units - clock1
        ages.append(age0 / 10000.0)
        f0, f1 = count_at(s0, rem0, first0, each0, age0), count_at(s1, rem1, first1, each1, age1)
        # A tempo change between the two frames, or reached by the first's update (its tick under way the old length).
        change = each0 != each1 or first0 != each0
        changes += each0 != each1
        px_tick = (width / rows) * (height / 768.0)
        for k in range(1, most + 1):
            if p0 + k * period >= p1:
                break
            since = k * period
            placed = (c0 if between else s0) + count_at(s0, rem0, first0, each0, since * units) - c0
            truth = c0 + (c1 - c0) * since / float(p1 - p0)
            (at_change if change else errors).append(abs(placed - truth) * px_tick)
            placed_fresh = (f0 if between else math.floor(f0)) + \
                count_at(s0, rem0, first0, each0, age0 + since * units) - f0
            truth_fresh = f0 + (f1 - f0) * since / float(p1 - p0)
            fresh.append(abs(placed_fresh - truth_fresh) * px_tick)
    if errors:
        print("  every frame's sub-frames as placed at %g Hz (up to %d a frame), against the game's frames as presented "
              "at %d lines: largest %.2f px, 99th percentile %.2f px, median %.2f px (%d sub-frames; %d frames not on "
              "time left out)" % (refresh, most, height, max(errors), percentile(errors, 99), statistics.median(errors),
                                  len(errors), off_time))
    if changes:
        print("  at a tempo change: %d of them, %d sub-frames placed across one, largest %.2f px, median %.2f px" % (
            changes, len(at_change), max(at_change) if at_change else 0.0,
            statistics.median(at_change) if at_change else 0.0))
    else:
        print("  at a tempo change: none in this run")
    if ages:
        print("  the score's clock read at each update: %.2f ms old at the median, %.2f at the 99th percentile, "
              "%.2f at most" % (statistics.median(ages), percentile(ages, 99), max(ages)))
        print("  the same sub-frames from each frame's count at its update's own time: largest %.2f px, 99th "
              "percentile %.2f px, median %.2f px" % (max(fresh), percentile(fresh, 99), statistics.median(fresh)))
    # The model against what was drawn: each sub-frame's count beside the model's at its refresh.
    drawn = []
    for r in pictures:
        k, frame = number(r, "k", int), number(r, "frame", int)
        if not k or frame not in state or frame not in present:
            continue
        s0, rem0, each0 = state[frame][:3]
        since = (number(r, "due", int) - present[frame]) * units
        start = count_at(s0, rem0, first[frame], each0, 0.0)
        placed = (start if between else s0) + count_at(s0, rem0, first[frame], each0, since) - start
        drawn.append(abs(number(r, "count") - placed))
    if drawn:
        print("  the model against the sub-frames drawn: largest difference %.4f ticks (%d)" % (max(drawn), len(drawn)))

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
