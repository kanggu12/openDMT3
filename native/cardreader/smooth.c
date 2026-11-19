/*
 * The smooth line (ingame.h smooth_*; OPENDMT3_MOTION_CLARITY=smooth, the Screen page's Motion): on a screen faster
 * than 60 Hz, the game's frame drawn again at each refresh between its own, with the judgement line where it is at
 * that refresh.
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

/* The score's clock against the counter: the clock is the interrupt time, read in steps (each reading at or behind
 * the time itself), so the time at a counter's reading is the counter plus the most of the readings' differences over
 * the last 64 frames (a minute's drift of the two clocks never stays in it); a hold (its length taken off the clock)
 * starts it again. */
#define BASE_FRAMES 64
static double g_base[BASE_FRAMES];
static int g_base_n, g_base_at;
static int64_t g_base_held;
static LARGE_INTEGER g_freq;

/* The sub-frames since the last summary: drawn and shown, and those there was no room for. */
static long g_shown, g_no_room;

/* The counter's ticks as the clock's 100 ns units. */
static double qpc_units(LONGLONG qpc)
{
    return (double)qpc * 1e7 / (double)g_freq.QuadPart;
}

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
    if (done || g_settings.motion != MOTION_SMOOTH)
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
    g_frame.shown = seen.shown;
    g_frame.qpc = seen.qpc;
    g_frame.lagged = score_lag(p, &g_frame.lag, &g_frame.target);
    /* The base: started again after a hold (the held total moved), else the most of the last frames'. */
    int64_t held = clock_held_total();
    if (held != g_base_held) {
        g_base_held = held;
        g_base_n = 0;
    }
    g_base[g_base_at] = (double)g_frame.clock.clock - qpc_units(seen.qpc);
    g_base_at = (g_base_at + 1) % BASE_FRAMES;
    if (g_base_n < BASE_FRAMES)
        g_base_n++;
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
    return g_on && g_frame.ok && g_base_n > 0 && g_start_rt && replay_whole();
}

double smooth_move(LONGLONG at)
{
    /* The score's time at the counter's reading `at`, by the base; its count there, not in whole ticks; the count
     * shown there (less the offset's lag as it grows); the line's move from where the frame drew it. */
    double base = g_base[0];
    for (int i = 1; i < g_base_n; i++)
        if (g_base[i] > base)
            base = g_base[i];
    int64_t time = (int64_t)(qpc_units(at) + base);
    double count = score_count_at(&g_frame.clock, time);
    double shown = g_frame.lagged ? chart_lag_peek(&g_frame.lag, count, g_frame.target) : count;
    return line_moved_by(&g_frame.clock, (double)g_frame.shown, shown);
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

void smooth_counted(int shown, int no_room)
{
    g_shown += shown;
    g_no_room += no_room;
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
                   "too big; the last %ld calls, %ld of the line's quads; %ld sub-frames shown, %ld with no room",
                   frames, now.whole - last.whole, now.other - last.other,
                   now.other > last.other ? " (see the line above)" : "", now.full - last.full, now.calls,
                   now.line_draws, g_shown, g_no_room);
    last = now;
    g_shown = g_no_room = 0;
}
