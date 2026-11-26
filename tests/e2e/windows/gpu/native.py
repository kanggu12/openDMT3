"""The native rate's proof (gpu/native.sh): two plays of the same flow, one with every state at 60 and one with the
song states at the display's refresh R, compared from what the layer wrote of each (its in-game log, the watch's rows).

    python3 native.py RUN60 RUNR RATE
    python3 native.py presses RUN60 RUNR RATE      the presses alone (gpu/judge.sh's runs at 60 and at R)

Each run folder holds ingame.log and watch.csv (native.sh's watch items: the state's class table `st`, the song HUD's
phase `hud`, song visual players' frames `sp654`, `ui84`, `ui88`, `ui154`, the judge's counts by level `j0`..`j6`, its
longest combo `maxc`). Judged, a line each:
  rate       the layer said so: every state at 60 in RUN60, the song states at R in RUNR, and the song's frames (and
             the guest's tutorial's) went at about that many a second there
  sequences  each sequence the game steps a frame at a time in a song (the HUD's phase cycle, in the tutorial too, and
             each player's run from its start to its stop or to its start again) as long in milliseconds at R as at
             60, within one frame of each (1000/60 + 1000/R ms)
  song end   each song's music start to its state's end as long at R as at 60, within the same
  results    each song's counts by level and longest combo the same at its end
  drawn      for a player whose drawn values are watched (columns PLAYER_dL_I: layer L's value I, beside PLAYER, its
             frame), in each song each value at R on a frame its player stepped (its frame moved) bit for bit one it
             drew at 60 at that frame, and on the frames between within the two steps' values (the native rate's
             drawn values between its ticks; with them off, the last step's)
  carried    for a player whose lists are watched (PLAYER_lK_b, PLAYER_lK_e: list K's first and end; PLAYER_lK_t: its
             first one's class table), their sizes and kinds through each song, said (what holds between the ticks)
  presses    the judge's windows the same at both rates (over both runs' presses, each judged distance one level, on
             either side of the note), so every note pressed in both is at the same level or at the one its own judged
             distance gives (a press read sooner at R falls in another window only as its own time does), and each
             press read no later after the time it was asked for at R than at 60 (the score's own count at the frame
             that read it: their median by the time asked, within 0.5 ms; with an audio offset too, which holds only
             the judged count back)
Exit 0 when every line holds.
"""
import csv
import re
import sys

MAIN = "00766474"
TUTORIAL = "00759734"
PLAYERS = ("sp654", "ui84", "ui88", "ui154")
LEVELS = ("j0", "j1", "j2", "j3", "j4", "j5", "j6")
MUSIC = re.compile(r"stream [0-9a-f]+ \(41943040 bytes.*plays from frame (\d+)")
PRESS = re.compile(r"press: music from frame (\d+), a note at tick (\d+), asked (-?\d+) ms after it, pressed at the "
                   r"score's own count [+-]\d+ \(([+-][\d.]+) ms\), judged at [+-]\d+ \(([+-][\d.]+) ms\): distance "
                   r"(\d+), level (\d+), the judge playing itself (\d)")


def rows(run):
    """The watch's rows: (frame, ms, {column: text})."""
    out = []
    for r in csv.DictReader(open(run + "/watch.csv")):
        out.append((int(r["frame"]), float(r["ms"]), r))
    return out


def songs(watch, table=MAIN):
    """Each stretch of rows in a state (the main game's unless given) that ended (another state came after it), in
    order."""
    out, cur = [], None
    for f, ms, r in watch:
        if r.get("st") == table:
            if cur is None:
                cur = []
                out.append(cur)
            cur.append((f, ms, r))
        else:
            cur = None
    # A song still playing when the run ended is no whole song.
    if out and watch and watch[-1][2].get("st") == table:
        out.pop()
    return out


def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def runs_of(song, column):
    """A player's runs in a song, in ms: the time between the frames its count starts again (a loop's turns), or,
    when it never starts again, from its count's first step to its last (a run that plays once)."""
    resets, steps = [], []
    last = None
    for f, ms, r in song:
        v = number(r.get(column))
        if v is None:
            last = None
            continue
        if last is not None:
            if v < last:
                resets.append(ms)
            elif v > last:
                steps.append(ms)
        last = v
    if len(resets) >= 2:
        return [b - a for a, b in zip(resets, resets[1:])]
    if len(steps) >= 2:
        return [steps[-1] - steps[0]]
    return []


def hud_periods(song):
    """The HUD phase's cycles in a song: ms between its wraps (the phase falling back)."""
    wraps = []
    last = None
    for f, ms, r in song:
        v = number(r.get("hud"))
        if v is None:
            continue
        if last is not None and v < last:
            wraps.append(ms)
        last = v
    return [b - a for a, b in zip(wraps, wraps[1:])]


def drawn_columns(watch):
    """The drawn values watched: {player column: [its drawn value columns]} (PLAYER_dL_I beside PLAYER)."""
    names = list(watch[0][2].keys()) if watch else []
    out = {}
    for name in names:
        m = re.match(r"(\w+)_d\d+_\d+$", name)
        if m and m.group(1) in names:
            out.setdefault(m.group(1), []).append(name)
    return out


def compare_drawn(a, b, rate, i, say):
    """A song's drawn values: at R on a stepped frame bit for bit one drawn at 60 at that frame, between steps within the
    two steps' values."""
    for player, columns in sorted(drawn_columns(a).items()):
        for col in columns:
            at60 = {}
            for f, ms, r in a:
                if r.get(player) not in (None, "") and r.get(col) not in (None, ""):
                    at60.setdefault(r[player], set()).add(r[col])
            steps = exact = between = inside = 0
            last = None
            pending = []
            for f, ms, r in b:
                n, v = r.get(player), r.get(col)
                if n in (None, "") or v in (None, ""):
                    last, pending = None, []
                    continue
                if last is None or n != last[0]:
                    # A stepped frame: its value one drawn at 60 at that frame.
                    steps += 1
                    exact += v in at60.get(n, ())
                    # The frames since the step before: within its value and this one's.
                    if last is not None:
                        lo, hi = sorted((float(last[1]), float(v)))
                        for w in pending:
                            between += 1
                            inside += lo - 1e-4 * (abs(lo) + 1) <= w <= hi + 1e-4 * (abs(hi) + 1)
                    last, pending = (n, v), []
                else:
                    pending.append(float(v))
            if steps:
                say(exact == steps and inside == between,
                    "drawn: song %d's %s at %d: %d stepped frames, %d bit for bit at 60's; %d between, %d within their "
                    "steps" % (i + 1, col, rate, steps, exact, between, inside))


def carried(song, i, rate, say):
    """A song's watched lists: their sizes and their first ones' class tables, said."""
    names = list(song[0][2].keys()) if song else []
    for name in sorted(names):
        m = re.match(r"(\w+)_l(\d)_b$", name)
        if not m:
            continue
        end, table = "%s_l%s_e" % (m.group(1), m.group(2)), "%s_l%s_t" % (m.group(1), m.group(2))
        sizes, tables = set(), set()
        for f, ms, r in song:
            try:
                sizes.add((int(r[end], 16) - int(r[name], 16)) // 4)
            except (KeyError, TypeError, ValueError):
                continue
            if r.get(table):
                tables.add(r[table])
        say(True, "carried: song %d at %d, %s's list %s: sizes %s, first ones' tables %s" %
            (i + 1, rate, m.group(1), m.group(2), sorted(sizes) or "-", sorted(tables) or "-"))


def median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def music_starts(run):
    return [int(m.group(1)) for m in (MUSIC.search(line) for line in open(run + "/ingame.log", errors="replace")) if m]


def presses(run):
    """The player's presses (not the guest's own play) by music, each by its note's tick: (asked ms, read ms: the
    score's own count at the frame the press was read, level, judged: its side of the note and its distance in the
    count's ticks)."""
    out = {}
    for line in open(run + "/ingame.log", errors="replace"):
        m = PRESS.search(line)
        if not m or m.group(8) == "1":
            continue
        judged = (float(m.group(5)) >= 0, int(m.group(6)))
        out.setdefault(int(m.group(1)), {})[int(m.group(2))] = (int(m.group(3)), float(m.group(4)), int(m.group(7)),
                                                                judged)
    return [out[k] for k in sorted(out)]


def compare_presses(run60, runr, rate, say):
    """The judge's windows the same at both rates, every note at the same level or the one its judged distance gives,
    each press read no later after its asked time at R."""
    p60, pr = presses(run60), presses(runr)
    say(bool(p60) and bool(pr), "presses: %d musics with presses at 60, %d at %d" % (len(p60), len(pr), rate))
    for i in range(min(len(p60), len(pr))):
        a, b = p60[i], pr[i]
        both = [t for t in a if t in b]
        # The judge's windows: over both runs, each judged distance (on its side of the note) gives one level.
        windows = {}
        for run in (a, b):
            for asked, read, level, judged in run.values():
                windows.setdefault(judged, set()).add(level)
        same_windows = all(len(levels) == 1 for levels in windows.values())
        same = sum(1 for t in both if a[t][2] == b[t][2])
        say(bool(both) and same_windows, "presses: music %d, %d notes in both, %d at the same level, %d at the level "
            "their own judged distance gives; the judge's windows the same at both rates (%d distances, each one "
            "level)" % (i + 1, len(both), same, len(both) - same, len(windows)))
        # By the time asked: each asked time's presses (on time, late) apart.
        for asked in sorted(set(a[t][0] for t in both)):
            da = median([abs(a[t][1] - a[t][0]) for t in both if a[t][0] == asked])
            db = median([abs(b[t][1] - b[t][0]) for t in both if b[t][0] == asked])
            if da is not None and db is not None:
                say(db <= da + 0.5, "presses: music %d, asked %+d ms: read %.1f ms after it at 60, %.1f ms at %d "
                    "(median)" % (i + 1, asked, da, db, rate))


def main():
    if sys.argv[1] == "presses":
        # python3 native.py presses RUN60 RUNR RATE: the presses alone (gpu/judge.sh's runs at 60 and at R).
        ok = True

        def say_p(good, text):
            nonlocal ok
            ok &= good
            print("%s %s" % ("ok  " if good else "FAIL", text))

        compare_presses(sys.argv[2], sys.argv[3], int(sys.argv[4]), say_p)
        print("PASS" if ok else "FAIL")
        return 0 if ok else 1
    # The rate as given: whole, or a display's exact one (119.88: its mode's whole hertz is what the layer says).
    run60, runr, rate = sys.argv[1], sys.argv[2], float(sys.argv[3])
    tol = 1000.0 / 60 + 1000.0 / rate
    ok = True

    def say(good, text):
        nonlocal ok
        ok &= good
        print("%s %s" % ("ok  " if good else "FAIL", text))

    log60 = open(run60 + "/ingame.log", errors="replace").read()
    logr = open(runr + "/ingame.log", errors="replace").read()
    say("native: every state at 60" in log60, "rate: every state at 60 in the run at 60")
    say("native: song states at %d Hz" % int(rate) in logr,
        "rate: the song states at %d Hz in the run at %g" % (int(rate), rate))
    w60, wr = rows(run60), rows(runr)
    # The guest's tutorial (a song state too, playing itself): its rate and the HUD's cycle.
    t60, tr = songs(w60, TUTORIAL), songs(wr, TUTORIAL)
    for i in range(min(len(t60), len(tr))):
        a, b = t60[i], tr[i]
        fps = (len(b) - 1) * 1000.0 / (b[-1][1] - b[0][1]) if len(b) > 1 else 0
        say(fps > rate * 0.8, "rate: the tutorial at %d went %.1f frames a second" % (rate, fps))
        pa, pb = median(hud_periods(a)), median(hud_periods(b))
        if pa is not None and pb is not None:
            say(abs(pa - pb) <= tol, "sequences: the tutorial's HUD phase cycle %.1f ms at 60, %.1f ms at %d" %
                (pa, pb, rate))
    s60, sr = songs(w60), songs(wr)
    n = min(len(s60), len(sr))
    say(n > 0, "songs: %d at 60, %d at %d (compared: %d)" % (len(s60), len(sr), rate, n))
    for i in range(n):
        a, b = s60[i], sr[i]
        fps = (len(b) - 1) * 1000.0 / (b[-1][1] - b[0][1]) if len(b) > 1 else 0
        say(fps > rate * 0.8, "rate: song %d at %d went %.1f frames a second" % (i + 1, rate, fps))
        # The HUD's phase cycle.
        pa, pb = median(hud_periods(a)), median(hud_periods(b))
        if pa is not None and pb is not None:
            say(abs(pa - pb) <= tol, "sequences: song %d's HUD phase cycle %.1f ms at 60, %.1f ms at %d" %
                (i + 1, pa, pb, rate))
        # Each player's runs.
        for col in PLAYERS:
            ra, rb = runs_of(a, col), runs_of(b, col)
            ma, mb = median(ra), median(rb)
            if ma is None or mb is None:
                continue
            say(abs(ma - mb) <= tol, "sequences: song %d's player %s runs %.1f ms at 60 (%d), %.1f ms at %d (%d)" %
                (i + 1, col, ma, len(ra), mb, rate, len(rb)))
        # The drawn values watched, and what the players carry.
        compare_drawn(a, b, rate, i, say)
        carried(b, i, rate, say)
        # The results at the song's end.
        ea, eb = a[-1][2], b[-1][2]
        same = all(ea.get(c) not in (None, "") and ea.get(c) == eb.get(c) for c in LEVELS + ("maxc",))
        say(same, "results: song %d's counts by level %s and longest combo %s at 60; %s and %s at %d" %
            (i + 1, "/".join(ea.get(c, "") for c in LEVELS), ea.get("maxc"),
             "/".join(eb.get(c, "") for c in LEVELS), eb.get("maxc"), rate))
    # The songs' ends from their music's start.
    ms60 = {f: ms for f, ms, _ in w60}
    msr = {f: ms for f, ms, _ in wr}
    st60, str_ = music_starts(run60), music_starts(runr)
    # The first music is the tutorial's; the songs' are the ones after it, as many as compared above.
    for i in range(n):
        if i + 1 >= len(st60) or i + 1 >= len(str_):
            break
        e60 = s60[i][-1][1] - ms60.get(st60[i + 1], s60[i][0][1])
        er = sr[i][-1][1] - msr.get(str_[i + 1], sr[i][0][1])
        say(abs(e60 - er) <= tol, "song end: song %d %.1f ms from its music's start at 60, %.1f ms at %d" %
            (i + 1, e60, er, rate))
    # The presses.
    compare_presses(run60, runr, rate, say)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
