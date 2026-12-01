/*
 * The native rate (ingame.h native_attach): the game's song states run at the display's refresh, each refresh a frame
 * of the game's own; every other state at 60, as before (logic.c native_rate, native_song_state).
 *
 * The game moves its chart, its notes, its judging, its videos, its fades and its state timers by time, so in a song
 * they need nothing; what it steps a frame at a time there is kept at 60 a second by three turns of its code, each
 * made only when the bytes at its place are those of the build measured (then all three, or none and 60 everywhere),
 * with a line in the log either way:
 *   - every visual player's update (AMLib's CVisualPlayer, its class table's slot 3: the .vce key frames of the
 *     judgement words, the rings, the combo, the HUD's effects) runs on the frames with a 60 Hz tick, with every ms
 *     its owner passed it since it last ran (logic.c vp_gather): its key frames step 60 a second, its timed parts get
 *     all of their time;
 *   - the song HUD's phase (a 1/60 step each draw, wrapped past 1) steps by 1 / native_hud_divisor(R) instead, its
 *     divisor's address in the instruction turned to ours: the same 61/60 s cycle, moving each frame;
 *   - the state's timer never waits for 16 ms since the last frame (the setting fixed_frame's wait, a hidden 60 a
 *     second; the jump around it always taken).
 * The ticks: in a song state, 60 a second by the times its frames are shown (logic.c tick_clock_frame: on time, a tick
 * every R/60 frames, each in the frame nearest it; after a late frame, the ones it missed), and the HUD's step by the
 * time each frame is shown after the one before (native_hud_step); outside a song state each frame has one, so a
 * visual player there runs every frame with its own ms, and the HUD steps as the game's own.
 *
 * Between the ticks a visual player's drawn values move on (logic.c vp_between): on a frame with no tick, a player its
 * owner updates that ran at the last tick draws its stepped values (positions, sizes, turns, colours) as far towards
 * its next step as the frame is past that tick, so they move each refresh; at each tick the game's own step draws them
 * exactly as at 60. Its images, its keys and its frame numbers stay on the ticks. A player drawn inside another (the
 * other's render targets) is moved with it; the other things a player carries (its other three lists) hold between
 * the ticks. OPENDMT3_BETWEEN=off leaves the drawn values on the ticks (measuring only).
 */
#include "ingame.h"

#include <stdio.h>
#include <string.h>

/* The visual players' layout (logic.c vp_between), as the build measured has it: the step's first bytes (its block's
 * +0xb28c, the layers done, in them) and the render target's test of its player at +0x2c; a render target's list in
 * the player (begin and end at +0xb344 and +0xb348) and the players' class table. */
#define VP_STEP 0x00419640
static const BYTE VP_STEP_BYTES[16] = {0x8b, 0x44, 0x24, 0x08, 0x8b, 0x90, 0x8c, 0xb2,
                                       0x00, 0x00, 0x8b, 0x4c, 0x24, 0x04, 0x83, 0xec};
#define RT_TEST 0x00417aff
static const BYTE RT_TEST_BYTES[4] = {0x83, 0x78, 0x2c, 0x00};
#define VP_TABLE 0x007a56b0
#define VP_TARGETS_FROM 0xb344
#define VP_TARGETS_TO 0xb348
#define VP_TARGETS_MOST 64

/* The game's manager and its state, as the build measured has them: the getter's bytes (push ebp; mov ebp, esp; mov
 * eax, [0x80dad8]; pop ebp; ret), the manager's pointer, its current state at +0x14 (that state's class table
 * first). */
#define MANAGER_GETTER 0x004567f0
static const BYTE MANAGER_BYTES[10] = {0x55, 0x8b, 0xec, 0xa1, 0xd8, 0xda, 0x80, 0x00, 0x5d, 0xc3};
#define MANAGER_AT 0x0080dad8
#define STATE_AT 0x14

/* The visual players' update: CVisualPlayer's class table's slot 3 (0x7a56b0 + 0xc) holds 0x4074d0, whose first bytes
 * (push ebp; mov ebp, esp; and esp, -8; push -1; push 0x73b50b; mov eax, fs:[0]) are checked too. thiscall, one
 * argument (the elapsed ms), ret 4. */
#define VP_SLOT 0x007a56bc
#define VP_UPDATE 0x004074d0
static const BYTE VP_BYTES[16] = {0x55, 0x8b, 0xec, 0x83, 0xe4, 0xf8, 0x6a, 0xff,
                                  0x68, 0x0b, 0xb5, 0x73, 0x00, 0x64, 0xa1, 0x00};

/* The song HUD's phase step (CPanelUi's draw 0x52b720 -> 0x52c860): fld1; fdiv dword [0x76751c] (a 60.0 four places
 * share); the instruction's address operand (its bytes 2 to 5) turned to our divisor. */
#define HUD_DIV_AT 0x0052caa4
static const BYTE HUD_DIV_BYTES[6] = {0xd8, 0x35, 0x1c, 0x75, 0x76, 0x00};

/* The state timer's tick (0x46d460): call 0x46d960 (the setting fixed_frame); movzx eax, al; test eax, eax; je to the
 * plain timer. The je (0x74 at 0x46d488) made a jmp (0xeb): never the wait. */
#define FIXED_AT 0x0046d47e
static const BYTE FIXED_BYTES[12] = {0xe8, 0xdd, 0x04, 0x00, 0x00, 0x0f, 0xb6, 0xc0, 0x85, 0xc0, 0x74, 0x1f};
#define FIXED_JE (FIXED_AT + 10)

/* The display's refresh the song states run at (0: off), whether the turns were made, and the frame's state; whether
 * the native rate is kept off to measure (OPENDMT3_NATIVE=off); why the turns were not made, for native_attach's one
 * line (logic.c native_line). */
static int g_rate, g_turned, g_checked, g_off;
static const char *g_not_turned = "";
static int g_not_turned_why = NATIVE_WHY_BUILD;
/* The state the last present saw (its class table), whether it is a song state, and whether a song stretch began with
 * the frame now due (its ticks then count from that frame's time). */
static uint32_t g_state;
static int g_in_song, g_song_began;
/* The song stretch's 60 Hz ticks; the time on the frame clock the last frame was given its ticks for; the next frame's
 * ticks and the HUD's divisor (read by the game's own instruction once turned). */
static TickClock g_clock;
static int64_t g_last_due;
static volatile int g_ticks = 1;
static float g_hud_div = 60.0f;
/* The next frame's share of a 60th of a second past the last tick (0: on a tick, or none to draw between), and
 * whether the players' drawn values move between the ticks (OPENDMT3_BETWEEN=off: measuring, they stay). */
static float g_share;
static int g_between = 1;
/* The visual players' kept time (game thread only). */
static VpGather g_gather;
/* The players' update as it was (thiscall, as a fastcall with an unused EDX). */
typedef void(__fastcall *VpUpdate)(void *player, void *edx, int dt);
static VpUpdate g_vp_real;
/* The players run and kept over the counter's lines, and those whose drawn values moved between the ticks (for the
 * log). */
static long g_runs, g_kept, g_moved;

/* A player's drawn values between the ticks, and those of the players drawn inside it (its render targets', each a
 * visual player of the same table that ran at the same tick, one level down). */
static void between(uint32_t player, long ran, int depth)
{
    uint32_t visual = *(const uint32_t *)(ULONG_PTR)(player + 8);
    vp_between(visual, player + VP_BLOCK_AT, g_share);
    g_moved++;
    if (depth > 0)
        return;
    uint32_t from = *(const uint32_t *)(ULONG_PTR)(player + VP_TARGETS_FROM);
    uint32_t to = *(const uint32_t *)(ULONG_PTR)(player + VP_TARGETS_TO);
    if (!from || to < from || (to - from) / 4 > VP_TARGETS_MOST)
        return;
    for (uint32_t at = from; at < to; at += 4) {
        uint32_t target = *(const uint32_t *)(ULONG_PTR)at;
        uint32_t inner = target ? *(const uint32_t *)(ULONG_PTR)(target + 0x2c) : 0;
        /* A visual player of the same table, stepped at the same tick as this one (its owner's update ran it). */
        if (inner && *(const uint32_t *)(ULONG_PTR)inner == VP_TABLE && vp_gather_ran(&g_gather, inner) == ran)
            between(inner, ran, depth + 1);
    }
}

/* How deep the real updates running now are: a player updated from inside another's (one it draws, or carries) runs
 * once a call, as its owner's run is already one a tick. */
static int g_inside;

/* Ours in the players' table: the update runs as many times as the frame has 60 Hz ticks (0 or 1 above 60 a second),
 * the first time with every ms kept since it last ran; on a frame with none, a steady player's drawn values move on. */
static void __fastcall our_vp_update(void *player, void *edx, int dt)
{
    int first, steady;
    uint32_t p = (uint32_t)(ULONG_PTR)player;
    if (g_inside) {
        /* Inside another player's run: once, with its owner's ms (counted as run, for its drawn values between). */
        vp_gather(&g_gather, p, dt, ingame_frame(), 1, &first, NULL);
        g_inside++;
        g_vp_real(player, edx, dt);
        g_inside--;
        g_runs++;
        return;
    }
    int runs = vp_gather(&g_gather, p, dt, ingame_frame(), g_ticks, &first, &steady);
    if (!runs) {
        g_kept++;
        if (steady && g_share > 0.0f)
            between(p, vp_gather_ran(&g_gather, p), 0);
    }
    for (int i = 0; i < runs; i++) {
        g_inside++;
        g_vp_real(player, edx, i == 0 ? first : 0);
        g_inside--;
        g_runs++;
    }
}

/* Whether `n` bytes at `at` are committed and as `want` (the build measured). */
static int bytes_are(ULONG_PTR at, const BYTE *want, size_t n)
{
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery((void *)at, &info, sizeof info) || info.State != MEM_COMMIT)
        return 0;
    return game_readable(at, n) && !memcmp((const void *)at, want, n);
}

/* `n` bytes written at `at` (code or a table): made writable for the write, its protection put back. */
static int write_at(ULONG_PTR at, const void *bytes, size_t n)
{
    DWORD old;
    if (!VirtualProtect((void *)at, n, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    memcpy((void *)at, bytes, n);
    VirtualProtect((void *)at, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)at, n);
    return 1;
}

/* The three turns, all or none: each place checked first, then each made; a line when made (when not, why is kept for
 * native_attach's one line, which says every state stays at 60). */
static int turn_all(void)
{
    uint32_t slot = 0;
    const char *left = NULL;
    if (!bytes_are(MANAGER_GETTER, MANAGER_BYTES, sizeof MANAGER_BYTES))
        left = "the game's manager";
    else if (!game_read(VP_SLOT, &slot, 4) || slot != VP_UPDATE || !bytes_are(VP_UPDATE, VP_BYTES, sizeof VP_BYTES))
        left = "the visual players' update";
    else if (!bytes_are(HUD_DIV_AT, HUD_DIV_BYTES, sizeof HUD_DIV_BYTES))
        left = "the song HUD's phase step";
    else if (!bytes_are(FIXED_AT, FIXED_BYTES, sizeof FIXED_BYTES))
        left = "the state timer's wait";
    else if (!bytes_are(VP_STEP, VP_STEP_BYTES, sizeof VP_STEP_BYTES) ||
             !bytes_are(RT_TEST, RT_TEST_BYTES, sizeof RT_TEST_BYTES))
        left = "the visual players' layout";
    if (left) {
        /* Another build of the game than the one measured: the first place found otherwise, for the one line. */
        static char why[128];
        snprintf(why, sizeof why, "another build of the game: %s is not where it was measured, nothing turned", left);
        g_not_turned = why;
        g_not_turned_why = NATIVE_WHY_BUILD;
        return 0;
    }
    vp_gather_start(&g_gather);
    g_vp_real = (VpUpdate)(ULONG_PTR)VP_UPDATE;
    uint32_t ours = (uint32_t)(ULONG_PTR)our_vp_update;
    uint32_t div_at = (uint32_t)(ULONG_PTR)&g_hud_div;
    BYTE jmp = 0xeb;
    if (!write_at(VP_SLOT, &ours, 4) || !write_at(HUD_DIV_AT + 2, &div_at, 4) || !write_at(FIXED_JE, &jmp, 1)) {
        /* Said in the one line (the places held the build's bytes, but one could not be written). */
        g_not_turned = "a turn could not be written";
        g_not_turned_why = NATIVE_WHY_TURNS;
        return 0;
    }
    ingame_log("native: turned the visual players' update (table 0x%08lx), the song HUD's phase step (0x%08lx) and "
               "the state timer's wait (0x%08lx), each as measured; the players' drawn values %s", (unsigned long)VP_SLOT,
               (unsigned long)HUD_DIV_AT, (unsigned long)FIXED_JE,
               g_between ? "move between the ticks" : "stay on the ticks (OPENDMT3_BETWEEN=off, measuring)");
    return 1;
}

/* The launcher's note of the songs' rate (openDMT3-songs.txt beside this DLL, read and removed when the game ends):
 * the rate the songs ran at last, why (NATIVE_WHY_NAMES) and the line said, written again whenever the line changes,
 * so the note holds how the game left it. */
static void note_songs(int hz, int why, const char *line)
{
    WCHAR path[MAX_PATH * 4];
    if (!ingame_beside(L"openDMT3-songs.txt", path, MAX_PATH * 4))
        return;
    FILE *f = _wfopen(path, L"w");
    if (!f)
        return;
    fprintf(f, "%d %s %s\n", hz, NATIVE_WHY_NAMES[why], line);
    fclose(f);
}

void native_attach(int refresh_hz, double refresh_exact, int own_clock, int motion, const ScreenRates *screen)
{
    /* The last line said: a line is said again only when what it says changes (a new rate, a new exact rate at the
     * same whole hertz, or a new reason for 60: a display at 60 that turns to 144 on another build says so). */
    static char said[320];
    int rate = native_rate(refresh_hz, own_clock, motion);
    if (rate && !g_checked) {
        /* The turns once a process, the first time a rate is asked for; a build not measured is never turned. */
        g_checked = 1;
        char v[8];
        g_between = !(GetEnvironmentVariableA("OPENDMT3_BETWEEN", v, sizeof v) > 0 && !lstrcmpiA(v, "off"));
        /* Measuring only (OPENDMT3_NATIVE=off): nothing turned, every state at 60, as on a build not measured (what
         * runs there, the smooth line, measured on this one). */
        g_off = GetEnvironmentVariableA("OPENDMT3_NATIVE", v, sizeof v) > 0 && !lstrcmpiA(v, "off");
        g_turned = !g_off && turn_all();
    }
    g_rate = rate && g_turned ? rate : 0;
    /* One line: the song states' rate, or every state at 60 and why; the first time, and whenever it says otherwise
     * (a reset at the same mode says nothing new). */
    char line[sizeof said];
    int why = native_line(line, sizeof line, g_rate, refresh_hz, refresh_exact, own_clock, motion, g_off,
                          g_not_turned, g_not_turned_why, screen);
    if (strcmp(line, said)) {
        ingame_log("native: %s", line);
        snprintf(said, sizeof said, "%s", line);
        /* The launcher's note says it too (its Screen page names a build the layer left at 60). */
        note_songs(g_rate ? g_rate : GAME_FPS, why, line);
    }
    if (!g_rate) {
        /* Back to the game's own steps everywhere (a turned HUD and players then act as at 60). */
        g_ticks = 1;
        g_hud_div = native_hud_divisor(GAME_FPS);
        g_in_song = g_song_began = 0;
        g_state = 0;
    }
}

int native_on(void)
{
    return g_rate > 0;
}

int native_frame(void)
{
    if (!g_rate)
        return 0;
    /* The state now (the frame just made left it so): its class table through the game's manager, read afresh (the
     * readable region kept by watch.c forgotten first: memory may have been let go since). */
    game_read_forget();
    uint32_t manager = 0, state = 0, table = 0;
    if (game_read(MANAGER_AT, &manager, 4) && manager && game_read(manager + STATE_AT, &state, 4) && state)
        game_read(state, &table, 4);
    int song = table && native_song_state(table);
    if (table != g_state) {
        g_state = table;
        if (song != g_in_song) {
            ingame_log("native: %s (state %08lx) at %d a second", song ? "a song state" : "out of the song states",
                       (unsigned long)table, song ? g_rate : GAME_FPS);
            /* Into the song states: their ticks count from the frame now due (the state's first, made at 60). */
            g_song_began = song;
        }
        g_in_song = song;
    }
    return song ? g_rate : GAME_FPS;
}

void native_next(int64_t due, int64_t period, int64_t frequency)
{
    if (!g_rate || !g_in_song) {
        /* Off, or a state at 60: a tick every frame and the HUD's own step, as the game's. */
        g_ticks = 1;
        g_hud_div = native_hud_divisor(GAME_FPS);
        g_share = 0.0f;
        g_last_due = due;
        g_song_began = 0;
        return;
    }
    if (g_song_began || !g_last_due) {
        /* The stretch's first tick: the frame before this one (the state's first, which had its tick at 60). */
        tick_clock_start(&g_clock, g_last_due ? g_last_due : due - period);
        g_song_began = 0;
    }
    /* The next frame's ticks by its time, and the HUD's step by the time it is shown after this one. */
    g_ticks = tick_clock_frame(&g_clock, due, period, frequency);
    g_hud_div = native_hud_step(g_rate, due - g_last_due, period, frequency);
    /* With no tick, how far past the last one it is shown (the players' drawn values that far towards their next step). */
    g_share = g_ticks || !g_between ? 0.0f : tick_clock_share(&g_clock, due, frequency);
    g_last_due = due;
}

void native_summary(void)
{
    /* Said only over a stretch where a player's update was kept for a tick (a song state's): elsewhere every frame has
     * its tick and the line would say nothing. */
    static long forgot_said;
    if (g_rate && (g_kept || g_gather.forgot != forgot_said))
        ingame_log("native: visual players run %ld times, kept %ld times (no tick), their drawn values moved between the "
                   "ticks %ld times; %ld forgotten for room", g_runs, g_kept, g_moved, g_gather.forgot);
    forgot_said = g_gather.forgot;
    g_runs = g_kept = g_moved = 0;
}
