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
#include "replay.h"

#include <string.h>

/* The score player's call of the line panel's draw, and the draw it reaches, in the build measured. */
#define LINE_DRAW_CALL 0x005314b8
#define LINE_DRAW 0x00517fe0

/* On (the choice made, the recorder and the mark in place), and the panel's own draw. */
static int g_on;
typedef void(__fastcall *ThisCall)(void *self, void *unused);
static ThisCall g_line_draw;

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
    g_on = 1;
    ingame_log("smooth line: the game's frames recorded, the line's draw followed");
}

int smooth_on(void)
{
    return g_on;
}

void smooth_frame_end(void)
{
    if (g_on)
        replay_frame_end();
}

void smooth_frame_start(void)
{
    if (g_on)
        replay_frame_start();
}

void smooth_reset(void)
{
    /* The record holds the frame's objects, which a reset of the device needs let go of. */
    if (g_on)
        replay_drop();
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
                   "too big; the last %ld calls, %ld of the line's quads", frames, now.whole - last.whole,
                   now.other - last.other, now.other > last.other ? " (see the line above)" : "",
                   now.full - last.full, now.calls, now.line_draws);
    last = now;
}
