/*
 * The judgement line drawn between the score's ticks (ingame.h place_*).
 *
 * The client's score player counts a song in whole ticks (2.65 ms at 118 bpm) and puts its line where the last one is.
 * At 60 frames a second that is unseen; at 240 a frame is 1.57 ticks, so the line went one tick, then two, in turn,
 * which the eye takes for a line that trembles as it sweeps. What the count leaves over is in the score player (what is
 * left to its next tick): the line is drawn that much further along its row, so it moves the same at every frame.
 *
 * The score player draws its line panel with one call (from 0x5314b8 to 0x517fe0, the panel in ECX, nothing on the
 * stack), and the panel holds its line's place along the row. That call is turned to ours, only when it holds exactly
 * what it held in the build measured: the place is moved by the part of a tick, the panel draws, and the place is put
 * back as the game left it. Only the picture: what the game counts and judges is its own whole ticks, as ever. The
 * panel's draws are marked for the recorder on the way (replay.c), which the smooth line draws again.
 */
#include "ingame.h"
#include "linemath.h"
#include "replay.h"

#include <string.h>

/* The score player's call of the line panel's draw, and the draw it reaches, in the build measured. */
#define LINE_DRAW_CALL 0x005314b8
#define LINE_DRAW 0x00517fe0
/* The panel's place along its row, the game's pixels (float): the draw adds it to the row's left edge, or takes it off
 * its right one. */
#define PANEL_PLACE 0x5c

/* The score player's fields, by their offsets (score.c and line.c have the others). */
#define SP_CLOCK 0x10        /* 64-bit: the clock its last update read */
#define SP_REM 0x18          /* double: what is left to the next tick, in the clock's 100 ns units */
#define SP_MS_PER_TICK 0x20  /* double: one tick's length, ms */
#define SP_PLAYING 0x2c      /* byte: the score plays */
#define SP_WIDTH 0x578       /* float: a row of the line's sweep, the game's pixels */
#define SP_MEASURE 0x5c0     /* 32-bit: a quarter of a row's ticks */

typedef void(__fastcall *ThisCall)(void *self, void *unused);
static ThisCall g_line_draw;
/* Whether the call is turned (-1: not tried), and whether the line is drawn between the ticks. */
static int g_turned = -1, g_between;
/* Where the line was last drawn along its row (the watch's, line.c). */
static float g_drawn;

/* The score as its last update left it (place_score): kept for that update, with the tempo and the count it ended
 * with, which the next one's tick under way began with. */
static struct {
    unsigned long updates;
    int ok;
    ScoreClock clock;
    double ms;
    uint32_t tick;
} g_score;

int place_score(ScoreClock *clock, ScoreSeen *seen)
{
    if (!score_seen(seen))
        return 0;
    if (seen->updates != g_score.updates) {
        const BYTE *p = seen->player;
        ScoreClock *c = &g_score.clock;
        g_score.updates = seen->updates;
        /* Playing (a score held at its end or not started keeps its line where it is). */
        g_score.ok = *(volatile BYTE *)(p + SP_PLAYING) != 0;
        if (g_score.ok) {
            c->tick = seen->real;
            c->rem = *(volatile double *)(p + SP_REM);
            c->clock = *(volatile int64_t *)(p + SP_CLOCK);
            c->ms_per_tick = *(volatile double *)(p + SP_MS_PER_TICK);
            c->row_ticks = *(volatile int32_t *)(p + SP_MEASURE) * 4;
            c->width = *(volatile float *)(p + SP_WIDTH);
            /* The tick under way at the last update's tempo when this update reached a change of it (and went on from
             * the last update's count, not a score started again). */
            c->rem_ms_per_tick =
                g_score.ms > 0 && g_score.ms != c->ms_per_tick && seen->real >= g_score.tick ? g_score.ms : 0.0;
            g_score.ms = c->ms_per_tick;
            g_score.tick = seen->real;
            g_score.ok = c->row_ticks > 0 && c->ms_per_tick > 0;
        }
    }
    *clock = g_score.clock;
    return g_score.ok;
}

/* How much further along its row than the whole tick `shown` the line is, in the game's pixels. */
static float part_of_a_tick(const ScoreClock *clock, const ScoreSeen *seen)
{
    double count = score_count_at(clock, clock->clock);
    /* With an audio offset, the count shown: the score's own less the lag, as it grows. */
    ChartLag lag;
    uint32_t target;
    if (score_lag(seen->player, &lag, &target))
        count = chart_lag_peek(&lag, count, target);
    double part = count - (double)seen->shown;
    /* Less than a tick either way, or not this frame's count (the game set it itself): left where the game has it. */
    if (!(part > -1.0 && part < 1.0))
        return 0.0f;
    return (float)line_moved_by(clock, 0.0, part);
}

float place_move(const ScoreClock *clock, const ScoreSeen *seen, float panel)
{
    /* The panel's place is the one the count shown gives (the panel took it from this update): only then is the part of
     * a tick the rest of it. The sums are the game's own (linemath.c), to the last bit but a rounding's. */
    float off = panel - line_pos(clock, seen->shown);
    if (!(off > -0.01f && off < 0.01f))
        return 0.0f;
    float move = part_of_a_tick(clock, seen);
    /* Inside its row: the next one's line is the other panel's draw. */
    if (panel + move < 0.0f || panel + move > clock->width)
        return 0.0f;
    return move;
}

/* The line panel's draw: its line a part of a tick further, its draws marked as the line's (and its bar counts'). */
static void __fastcall our_line_draw(void *panel, void *unused)
{
    volatile float *place = (volatile float *)((BYTE *)panel + PANEL_PLACE);
    float own = *place, move = 0.0f;
    ScoreClock clock;
    ScoreSeen seen;
    if (g_between && place_score(&clock, &seen))
        move = place_move(&clock, &seen, own);
    g_drawn = own + move;
    if (move != 0.0f)
        *place = g_drawn;
    replay_line(1);
    g_line_draw(panel, unused);
    replay_line(0);
    /* As the game left it, unless the draw itself set it. */
    if (move != 0.0f && *place == g_drawn)
        *place = own;
}

float place_drawn(void)
{
    return g_drawn;
}

int place_attach(void)
{
    /* Once a process: a device made again finds it done. */
    if (g_turned >= 0)
        return g_turned;
    g_turned = 0;
    /* The call measured: E8 and the draw's distance from the next instruction. */
    BYTE *call = (BYTE *)LINE_DRAW_CALL;
    BYTE want[5] = {0xe8};
    LONG rel = (LONG)(LINE_DRAW - (LINE_DRAW_CALL + 5));
    memcpy(want + 1, &rel, 4);
    if (!game_readable(LINE_DRAW_CALL, 5) || memcmp(call, want, 5)) {
        ingame_log("line: the score player's draw is not where it was measured: the line at the score's whole ticks");
        return 0;
    }
    g_line_draw = (ThisCall)(void *)LINE_DRAW;
    LONG to_ours = (LONG)((BYTE *)(void *)our_line_draw - (call + 5));
    DWORD old;
    if (!VirtualProtect(call + 1, 4, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    memcpy(call + 1, &to_ours, 4);
    VirtualProtect(call + 1, 4, old, &old);
    FlushInstructionCache(GetCurrentProcess(), call, 5);
    g_turned = 1;
    /* The score player's update followed (score.c), for what its count leaves over. OPENDMT3_LINE_PLACE=ticks (measuring
     * only) keeps the line at the whole ticks. */
    char v[8];
    int ticks = GetEnvironmentVariableA("OPENDMT3_LINE_PLACE", v, sizeof v) > 0 && !lstrcmpiA(v, "ticks");
    g_between = !ticks && score_follow();
    ingame_log("line: the judgement line is drawn %s", g_between ? "between the score's ticks" : "at the score's ticks");
    return 1;
}
