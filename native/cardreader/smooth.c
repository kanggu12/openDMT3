/*
 * The smooth line (ingame.h smooth_*): on a screen faster than 60 Hz where the native rate does not run the songs at
 * its refresh (native.c: a build of the game other than the one measured, or OPENDMT3_NATIVE=off to measure), with
 * motion clarity off, the game's frame drawn again at each refresh between its own, with the judgement line where it
 * is at that refresh.
 *
 * Here: the game's frames recorded (replay.c) from the end of each of its presents to the start of the next, and the
 * line panel's draw marked inside them, so the recorder knows the line's quads. The client's score player draws its
 * line panel with one call (from 0x5314b8 to 0x517fe0, the panel in ECX, nothing on the stack); that call is turned
 * to ours, only when it holds exactly what it held in the build measured, which marks the panel's draws and calls it.
 * Without that mark, or with no recorder, nothing is drawn again and the log says so.
 */
#include "ingame.h"
#include "linemath.h"
#include "replay.h"

#include <stdio.h>
#include <string.h>

/* The score player's call of the line panel's draw, and the draw it reaches, in the build measured. */
#define LINE_DRAW_CALL 0x005314b8
#define LINE_DRAW 0x00517fe0

/* On (the choice made, the recorder and the mark in place), and the panel's own draw. */
static int g_on;
typedef void(__fastcall *ThisCall)(void *self, void *unused);
static ThisCall g_line_draw;

/* The device's state at the start of the frame being recorded and at its end (state blocks of the layer's own, so
 * their Capture and Apply are never recorded), and the render target and depth surface the frame started with. */
static IDirect3DStateBlock9 *g_start, *g_end;
static IDirect3DSurface9 *g_start_rt, *g_start_ds;

/* The score as the frame left it: its clock (the score's own count), the count shown, when it was updated, the audio
 * offset's lag; ok when a score was updated in this frame and plays. */
static struct {
    int ok;
    ScoreClock clock;
    uint32_t shown;
    LONGLONG qpc;
    ChartLag lag;
    uint32_t target;
    int lagged;
} g_frame;
static unsigned long g_updates;

/* The counter's rate, and when the game's own frame was presented: a sub-frame shows the line where the score is that
 * much later than at the frame's own update, so each picture, the game's own and its sub-frames, is a refresh further
 * on the frame's own timeline (the game's frames show the score as of their update, a lead before their present; the
 * sub-frames keep that, and step evenly into the next frame). */
static LARGE_INTEGER g_freq;
static LONGLONG g_presented;

/* The sub-frames since the last summary: drawn and shown, and those there was no room for; a sub-frame's time of
 * late, ms. */
static long g_shown, g_no_room;
static double g_late_ms;

/* Measuring (OPENDMT3_SMOOTH_WATCH=FILE): a row each picture presented, the game's own (k 0) and each sub-frame,
 * with its times by the counter, the line's move, the count shown there, and its GPU time from timestamps read a frame
 * later. The queries: a disjoint and a frequency a frame, two timestamps a picture. */
#define WATCH_PICTURES 16
static FILE *g_watch_rows;
static IDirect3DQuery9 *g_q_disjoint, *g_q_freq, *g_q_stamp[WATCH_PICTURES][2];
static struct {
    long frame;
    int k;
    LONGLONG due, start, drawn, presented;
    double dx, count, ms_per_tick;
    uint32_t shown;
    int row_ticks, timed;
    float width;
} g_rows[WATCH_PICTURES];
static int g_nrows, g_issued;

/* The line panel's draw: the draws it makes are the line's (and its bar counts'). */
static void __fastcall our_line_draw(void *panel, void *unused)
{
    replay_line(1);
    g_line_draw(panel, unused);
    replay_line(0);
}

/* The score player's call turned to our_line_draw, when it holds the call measured; 1 when turned. */
static int turn_line_draw(void)
{
    BYTE *call = (BYTE *)LINE_DRAW_CALL;
    BYTE want[5] = {0xe8};
    LONG rel = (LONG)(LINE_DRAW - (LINE_DRAW_CALL + 5));
    memcpy(want + 1, &rel, 4);
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery(call, &info, sizeof info) || info.State != MEM_COMMIT || memcmp(call, want, 5))
        return 0;
    g_line_draw = (ThisCall)(void *)LINE_DRAW;
    LONG to_ours = (LONG)((BYTE *)(void *)our_line_draw - (call + 5));
    DWORD old;
    if (!VirtualProtect(call + 1, 4, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    memcpy(call + 1, &to_ours, 4);
    VirtualProtect(call + 1, 4, old, &old);
    FlushInstructionCache(GetCurrentProcess(), call, 5);
    return 1;
}

void smooth_attach(IDirect3DDevice9 *dev, int ex)
{
    /* Once a process: a device made again shares the table, turned already. */
    static int done;
    if (done || g_settings.motion != MOTION_OFF)
        return;
    done = 1;
    /* This DLL's image: calls returning into it are the layer's own, never recorded. */
    const IMAGE_DOS_HEADER *dos = (const IMAGE_DOS_HEADER *)g_module;
    const IMAGE_NT_HEADERS *nt = (const IMAGE_NT_HEADERS *)((const BYTE *)g_module + dos->e_lfanew);
    replay_self(g_module, (const BYTE *)g_module + nt->OptionalHeader.SizeOfImage);
    if (!turn_line_draw()) {
        ingame_log("smooth line: the score player's draw is not where it was measured: no smooth line");
        return;
    }
    if (!replay_wrap(dev, ex ? REPLAY_TABLE_9EX : REPLAY_TABLE_9)) {
        ingame_log("smooth line: the device's table could not be followed: no smooth line");
        return;
    }
    /* The score player's update followed (score.c), for its clock at each frame. */
    if (!score_follow()) {
        ingame_log("smooth line: the score player's update could not be followed: no smooth line");
        return;
    }
    /* The frame's two states, the layer's own (their making is the layer's call, never recorded). */
    if (FAILED(dev->lpVtbl->CreateStateBlock(dev, D3DSBT_ALL, &g_start)) ||
        FAILED(dev->lpVtbl->CreateStateBlock(dev, D3DSBT_ALL, &g_end))) {
        ingame_log("smooth line: no state blocks: no smooth line");
        return;
    }
    QueryPerformanceFrequency(&g_freq);
    /* Measuring only: the pictures' rows, and the queries that time them on the GPU. */
    char path[MAX_PATH];
    DWORD got = GetEnvironmentVariableA("OPENDMT3_SMOOTH_WATCH", path, sizeof path);
    if (got && got < sizeof path && (g_watch_rows = fopen(path, "w"))) {
        fprintf(g_watch_rows, "frame,k,due,start,drawn,presented,qpc_freq,dx,count,frame_shown,ms_per_tick,row_ticks,"
                              "width,gpu_us\n");
        int ok = SUCCEEDED(dev->lpVtbl->CreateQuery(dev, D3DQUERYTYPE_TIMESTAMPDISJOINT, &g_q_disjoint)) &&
                 SUCCEEDED(dev->lpVtbl->CreateQuery(dev, D3DQUERYTYPE_TIMESTAMPFREQ, &g_q_freq));
        for (int i = 0; ok && i < WATCH_PICTURES; i++)
            ok = SUCCEEDED(dev->lpVtbl->CreateQuery(dev, D3DQUERYTYPE_TIMESTAMP, &g_q_stamp[i][0])) &&
                 SUCCEEDED(dev->lpVtbl->CreateQuery(dev, D3DQUERYTYPE_TIMESTAMP, &g_q_stamp[i][1]));
        ingame_log("smooth line: watching each picture presented (measuring)%s", ok ? "" : ", no GPU times");
        if (!ok)
            g_q_disjoint = NULL;
    }
    g_on = 1;
    ingame_log("smooth line: the game's frames recorded, the line's draw followed");
}

int smooth_on(void)
{
    return g_on;
}

/* A COM object let go of, its pointer cleared. */
#define LET_GO(p)                                                                                                     \
    do {                                                                                                               \
        if (p) {                                                                                                       \
            (p)->lpVtbl->Release(p);                                                                                   \
            (p) = NULL;                                                                                                \
        }                                                                                                              \
    } while (0)

/* The score as this frame's update left it, and the clock base from it. */
/* The tempo the score's last update ended with and the tick it reached: the next update counts with that tempo, so
 * the tick under way after a tempo change it reaches keeps the length it began with. */
static double g_last_ms;
static uint32_t g_last_tick;

static void take_score(void)
{
    ScoreSeen seen;
    g_frame.ok = 0;
    if (!score_seen(&seen) || seen.updates == g_updates)
        return;
    g_updates = seen.updates;
    const BYTE *p = seen.player;
    /* Playing (a score held at its end or not started is not drawn again). */
    if (!*(volatile BYTE *)(p + 0x2c))
        return;
    g_frame.clock.tick = seen.real;
    g_frame.clock.rem = *(volatile double *)(p + 0x18);
    g_frame.clock.clock = *(volatile int64_t *)(p + 0x10);
    g_frame.clock.ms_per_tick = *(volatile double *)(p + 0x20);
    g_frame.clock.row_ticks = *(volatile int32_t *)(p + 0x5c0) * 4;
    g_frame.clock.width = *(volatile float *)(p + 0x578);
    /* The tick under way at the last update's tempo when this update reached a change of it (and went on from the last
     * update's count, not a score started again). */
    double ms = g_frame.clock.ms_per_tick;
    g_frame.clock.rem_ms_per_tick = g_last_ms > 0 && g_last_ms != ms && seen.real >= g_last_tick ? g_last_ms : 0.0;
    g_last_ms = ms;
    g_last_tick = seen.real;
    g_frame.shown = seen.shown;
    g_frame.qpc = seen.qpc;
    g_frame.lagged = score_lag(p, &g_frame.lag, &g_frame.target);
    g_frame.ok = g_frame.clock.row_ticks > 0 && g_frame.clock.ms_per_tick > 0;
}

void smooth_frame_end(IDirect3DDevice9 *dev)
{
    if (!g_on)
        return;
    replay_frame_end();
    /* The device's state as the game left it at its present, and the score as its frame left it. */
    g_end->lpVtbl->Capture(g_end);
    (void)dev;
    take_score();
}

void smooth_frame_start(IDirect3DDevice9 *dev)
{
    if (!g_on)
        return;
    /* The state the game's next frame starts from, its target and depth with it. */
    g_start->lpVtbl->Capture(g_start);
    LET_GO(g_start_rt);
    LET_GO(g_start_ds);
    dev->lpVtbl->GetRenderTarget(dev, 0, &g_start_rt);
    dev->lpVtbl->GetDepthStencilSurface(dev, &g_start_ds);
    replay_frame_start();
}

void smooth_reset(void)
{
    /* The record and the frame's surfaces hold the device's objects, which a reset needs let go of. */
    if (!g_on)
        return;
    replay_drop();
    LET_GO(g_start_rt);
    LET_GO(g_start_ds);
    g_frame.ok = 0;
}

int smooth_ready(void)
{
    return g_on && g_frame.ok && g_presented && g_start_rt && replay_whole();
}

void smooth_presented(LONGLONG at)
{
    g_presented = at;
}

double smooth_move(LONGLONG at)
{
    /* The time from the frame's own present to the counter's reading `at`, in the clock's units (whole numbers, then
     * small); the score's count that much after the frame's update, and at its update, not in whole ticks; the counts
     * shown (less the offset's lag as it grows); the line's move between them. */
    int64_t since = at > g_presented ? counter_units(at - g_presented, g_freq.QuadPart) : 0;
    double from = score_count_at(&g_frame.clock, g_frame.clock.clock);
    double to = score_count_at(&g_frame.clock, g_frame.clock.clock + since);
    if (g_frame.lagged) {
        from = chart_lag_peek(&g_frame.lag, from, g_frame.target);
        to = chart_lag_peek(&g_frame.lag, to, g_frame.target);
    }
    return line_moved_by(&g_frame.clock, from, to);
}

int smooth_draw(IDirect3DDevice9 *dev, LONGLONG at)
{
    if (!smooth_ready())
        return 0;
    return smooth_redraw(dev, smooth_move(at));
}

int smooth_redraw(IDirect3DDevice9 *dev, double dx)
{
    if (!smooth_ready())
        return 0;
    /* The upper row's line sweeps to the right, the lower row's (drawn flipped) to the left; the rows split at the
     * game's y 418 (the line's quads 63.5 to 418.5 and 417.5 to 772.5). */
    ReplayMove move = {dx, -dx, 418.0f};
    /* From the frame's own start: its state, its target and depth. */
    g_start->lpVtbl->Apply(g_start);
    dev->lpVtbl->SetRenderTarget(dev, 0, g_start_rt);
    dev->lpVtbl->SetDepthStencilSurface(dev, g_start_ds);
    int drawn = replay_run(dev, &move);
    /* Back to the state the game left at its present (the chain puts its target and depth back after). */
    g_end->lpVtbl->Apply(g_end);
    return drawn;
}

/* The last frame's rows written, their GPU times read now (a frame later: done by then, or waited for). */
static void write_rows(void)
{
    if (!g_watch_rows || !g_nrows)
        return;
    UINT64 freq = 0;
    BOOL disjoint = TRUE;
    int have = g_issued && g_q_disjoint;
    while (have && g_q_disjoint->lpVtbl->GetData(g_q_disjoint, &disjoint, sizeof disjoint, D3DGETDATA_FLUSH) == S_FALSE)
        ;
    while (have && g_q_freq->lpVtbl->GetData(g_q_freq, &freq, sizeof freq, D3DGETDATA_FLUSH) == S_FALSE)
        ;
    for (int i = 0; i < g_nrows; i++) {
        double gpu = -1;
        if (have && !disjoint && freq && g_rows[i].timed) {
            UINT64 a = 0, b = 0;
            while (g_q_stamp[i][0]->lpVtbl->GetData(g_q_stamp[i][0], &a, sizeof a, D3DGETDATA_FLUSH) == S_FALSE)
                ;
            while (g_q_stamp[i][1]->lpVtbl->GetData(g_q_stamp[i][1], &b, sizeof b, D3DGETDATA_FLUSH) == S_FALSE)
                ;
            gpu = b > a ? (double)(b - a) * 1e6 / (double)freq : 0;
        }
        fprintf(g_watch_rows, "%ld,%d,%lld,%lld,%lld,%lld,%lld,%.4f,%.4f,%u,%.6f,%d,%.2f,%.1f\n", g_rows[i].frame,
                g_rows[i].k, (long long)g_rows[i].due, (long long)g_rows[i].start, (long long)g_rows[i].drawn,
                (long long)g_rows[i].presented, (long long)g_freq.QuadPart, g_rows[i].dx, g_rows[i].count,
                g_rows[i].shown, g_rows[i].ms_per_tick, g_rows[i].row_ticks, (double)g_rows[i].width, gpu);
    }
    fflush(g_watch_rows);
    g_nrows = 0;
    g_issued = 0;
}

int smooth_watching(void)
{
    return g_watch_rows != NULL;
}

void smooth_watch_begin(void)
{
    /* The last frame's rows first; this frame's GPU times between a disjoint's begin and end. */
    write_rows();
    if (g_watch_rows && g_q_disjoint) {
        g_q_disjoint->lpVtbl->Issue(g_q_disjoint, D3DISSUE_BEGIN);
        g_issued = 1;
    }
}

void smooth_watch_stamp(int k, int end)
{
    /* A picture's GPU work between its two timestamps (k 0: the game's own frame's, not timed here). */
    if (!g_watch_rows || !g_issued || g_nrows >= WATCH_PICTURES || k <= 0)
        return;
    g_q_stamp[g_nrows][end]->lpVtbl->Issue(g_q_stamp[g_nrows][end], D3DISSUE_END);
}

void smooth_watch_row(long frame, int k, LONGLONG due, LONGLONG start, LONGLONG drawn, LONGLONG presented)
{
    if (!g_watch_rows || g_nrows >= WATCH_PICTURES)
        return;
    /* The line's move and the count shown at that picture's refresh (the game's own: none, the frame's own count). */
    double dx = k > 0 ? smooth_move(due) : 0.0;
    g_rows[g_nrows].frame = frame;
    g_rows[g_nrows].k = k;
    g_rows[g_nrows].due = due;
    g_rows[g_nrows].start = start;
    g_rows[g_nrows].drawn = drawn;
    g_rows[g_nrows].presented = presented;
    g_rows[g_nrows].dx = dx;
    g_rows[g_nrows].count = g_frame.clock.row_ticks > 0 && g_frame.clock.width > 0
                                ? (double)g_frame.shown + dx * (double)g_frame.clock.row_ticks /
                                                              (double)g_frame.clock.width
                                : 0.0;
    g_rows[g_nrows].timed = k > 0 && g_issued;
    /* The frame's own as it stood then (the rows are written a frame later). */
    g_rows[g_nrows].shown = g_frame.shown;
    g_rows[g_nrows].ms_per_tick = g_frame.clock.ms_per_tick;
    g_rows[g_nrows].row_ticks = g_frame.clock.row_ticks;
    g_rows[g_nrows].width = g_frame.clock.width;
    g_nrows++;
}

void smooth_watch_end(void)
{
    if (g_watch_rows && g_issued) {
        g_q_disjoint->lpVtbl->Issue(g_q_disjoint, D3DISSUE_END);
        g_q_freq->lpVtbl->Issue(g_q_freq, D3DISSUE_END);
    }
}

void smooth_counted(int shown, int no_room, double late_ms)
{
    g_shown += shown;
    g_no_room += no_room;
    g_late_ms = late_ms;
}

void smooth_summary(void)
{
    if (!g_on)
        return;
    /* What the recorder saw since the last line: the frames, those recorded whole, and why the rest were not. */
    static ReplayCounts last;
    ReplayCounts now = replay_counts();
    long frames = now.frames - last.frames;
    if (frames > 0)
        ingame_log("smooth line: %ld frames recorded, %ld whole, %ld with a method the recorder does not know%s, %ld "
                   "too big; the last %ld calls, %ld of the line's quads; %ld sub-frames shown, %ld with no room (a "
                   "sub-frame's time of late %.2f ms)",
                   frames, now.whole - last.whole, now.other - last.other,
                   now.other > last.other ? " (see the line above)" : "", now.full - last.full, now.calls,
                   now.line_draws, g_shown, g_no_room, g_late_ms);
    last = now;
    g_shown = g_no_room = 0;
}
