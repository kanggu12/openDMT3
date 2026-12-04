/*
 * The score's clock (ingame.h clock_*): the game's chart held still with the game, and moving on evenly with its frames.
 *
 * The client's score player counts a song in ticks on the system's interrupt time, which it reads in one place of its
 * code (0x42e6a0, called when a score starts and at each frame's update), the only read of that time in the client.
 * That read is turned to openDMT3's own, for three things:
 *
 * - While openDMT3 holds the game still in a song (the menu, the question, the sound panel, the game minimised), the
 *   song's music is stopped where it was, but the interrupt time runs on: when the game went on, its next update counted
 *   every tick of the hold at once, and the chart ran that far ahead of its music. openDMT3's read leaves the time held
 *   out: the chart stops with the music and goes on with it.
 * - The interrupt time goes in the steps of the system's timer (a millisecond where a program asks for it as the client
 *   does, 10 to 16 under Wine), so frames 4.2 ms apart saw 4 and 5 ms go by, or none and 10. openDMT3's read is the
 *   performance counter in the interrupt time's units, set beside it once.
 * - A frame's update comes a little sooner or later before the frame is shown (when the display let the last one go,
 *   what the PC is doing). The read for a frame's count is the frame's own time on the frame clock less what its update
 *   comes before it on the whole (logic.c chart_clock_frame): frames an even time apart count an even time.
 *
 * And with the pacing locked to the music, the chart's time is kept with its song's music (logic.c ChartMusic): the two
 * run on clocks of their own, the system's and the sound device's, and were only ever started together.
 *
 * Only when the client's read holds exactly what it held in the build measured; otherwise nothing is changed and the log
 * says so (a hold then lets the chart run on, as before).
 *
 * openDMT3's read (clock_score_read) changes nothing but the result in EDX:EAX, as the client's own does: the client's
 * compiler may count on every other register and the flags being left as they were. The times it calls here are whole
 * numbers (Direct3D has set the thread's floating point to single precision, in which a time is known to 10 ms or so);
 * only their small differences are not, and the client has nothing on the floating point's stack at its count. The held total is published as Windows publishes a time in its shared page (the second high word first, the
 * low word, the first high word last) and never read torn: it is written on the game's thread alone, and the
 * client also reads its clock on a thread of its own while it loads a song (its eye-catch screens make the score player
 * there).
 *
 * The same read starts the score's count at each frame's update: there (its return address the count's,
 * g_clock_count_return) the score player's count is first put back as the score left it when an audio offset set it back
 * (score.c score_before_count, with the score player the client's ECX holds there), before the count goes on from it.
 * Called from anywhere else (a score's start, on whatever thread) it is the time now.
 */
#include "ingame.h"

#include <string.h>

/* The client's read of the interrupt time and its bytes in the build measured: push ebp; mov ebp, esp; the high word
 * from 0x7ffe000c and the low word from 0x7ffe0008 into EDX:EAX (each with a DS prefix); pop ebp; ret. */
#define CLOCK_READ 0x0042e6a0
static const BYTE CLOCK_BYTES[18] = {0x55, 0x8b, 0xec, 0x3e, 0x8b, 0x15, 0x0c, 0x00, 0xfe,
                                     0x7f, 0x3e, 0xa1, 0x08, 0x00, 0xfe, 0x7f, 0x5d, 0xc3};

/* What is taken off the time: the time the game was held still, less what the chart was moved on to keep it with its
 * music, in 100 ns units, as Windows keeps a time in its shared page: its high word twice and its low word between. */
static volatile LONG g_clock_held_high1, g_clock_held_high2;
static volatile ULONG g_clock_held_low;
/* Where the client's call of the read in the score's count returns to, once the count is the one measured (0 before: a
 * return address is never 0). Not static: the assembly names it. */
volatile ULONG g_clock_count_return;

/* The score's count in the build measured, and where its first call, the clock read, returns to; its first bytes: push
 * ebp; mov ebp, esp; sub esp, 0x1c; mov [ebp-0x1c], ecx; then the call (from 0x700479 to 0x42e6a0): ECX is still the
 * score player at that call. */
#define COUNT 0x00700470
#define COUNT_RETURN 0x0070047e
static const BYTE COUNT_BYTES[14] = {0x55, 0x8b, 0xec, 0x83, 0xec, 0x1c, 0x89,
                                     0x4d, 0xe4, 0xe8, 0x22, 0xe2, 0xd2, 0xff};

/* The performance counter's rate, and the interrupt time less the counter's, both in 100 ns units, as they stood when
 * the read was turned: the time goes on from the interrupt time's. */
static LONGLONG g_freq;
static int64_t g_from;
/* The frames' own time (logic.c): of the thread the client counts its score on, the game's. */
static ChartClock g_frames;
/* OPENDMT3_CHART_CLOCK=now (measuring only): each count at the time now, as before 0.8.1 but for the counter's steps, and
 * the chart left to itself. */
static int g_now_only;
/* The chart kept with its song's music: whether it is to be, its sums, the last count (whose, its time), and the time of
 * the note the music was started by (0: not known). */
static int g_follow;
static ChartMusic g_music;
static BYTE *g_player;
static int64_t g_last, g_note;
/* How far behind its note each song's music has begun so far (logic.c). */
static ChartUsual g_usual;

/* The score player's fields, by their offsets (score.c has the others). */
#define SP_REM 0x18          /* double: what is left to the next tick, in 100 ns units */
#define SP_MS_PER_TICK 0x20  /* double: one tick's length, ms */

/* What is taken off the time from now on. One writer only (the game's thread, at a hold's end and in a score's count):
 * published second high word first, the low word, the first high word last, so a read between sees the two high words
 * differ and reads again. */
static void taken_off(int64_t total)
{
    g_clock_held_high2 = (LONG)(total >> 32);
    g_clock_held_low = (ULONG)total;
    g_clock_held_high1 = (LONG)(total >> 32);
}

/* The time now, nothing taken off. */
int64_t clock_now(void)
{
    LARGE_INTEGER at;
    QueryPerformanceCounter(&at);
    return counter_units(at.QuadPart, g_freq) + g_from;
}

/* The client's read anywhere but in the score's count: the time now less the held total. Not static: the assembly names
 * it, as the next one. */
int64_t clock_read_now(void)
{
    return clock_now() - clock_held_total();
}

void clock_song_starts(double place)
{
    g_note = 0;
    /* Played from a score's update: its count was read a moment ago. */
    int64_t now = clock_read_now();
    if (!g_player || now - g_last > 1000000)
        return;
    double step = *(volatile double *)(g_player + SP_MS_PER_TICK) * 10000.0;
    double left = *(volatile double *)(g_player + SP_REM);
    if (!(step > 0) || !(left >= 0) || left > step)
        return;
    /* A note a frame comes late to is played from where it would be by now: `place` is that, in whole milliseconds (the
     * client cuts it) of the whole ticks gone by since. The ticks it was, then, and what is gone of the one under way. */
    int ticks = (int)((place + 0.5) * 10000.0 / step + 0.5);
    g_note = g_last - (int64_t)(step - left) - (int64_t)(ticks * step);
}

/* The chart's time `at` kept with its song's music; what is added to it. */
static int64_t keep_with_music(int64_t at, LONGLONG frame)
{
    double place, seek;
    long song;
    if (!sound_song_place(&place, &song)) {
        chart_music_stop(&g_music);
        return 0;
    }
    /* Its place at the frame's own time: read now, a moment before or after it. */
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    place += (double)(frame - now.QuadPart) * 1000.0 / (double)g_freq;
    int was = g_music.on && g_music.song == song && g_music.based;
    int64_t add = chart_music_frame(&g_music, song, at, (double)(at - g_last) / 10000.0, place, &seek);
    if (!was && g_music.based && g_note) {
        /* Its start is known: how long after its note it began to sound as the device has it. That goes by whatever of the
         * device's steps (10 ms mostly) the start fell in, so each song is kept at what they came to on the whole. */
        double behind = (double)(g_music.base - g_note) / 10000.0;
        if (behind > -100 && behind < 250) {
            double usual = chart_usual(&g_usual, behind);
            if (behind - usual > -CHART_USUAL_NEAR && behind - usual < CHART_USUAL_NEAR)
                chart_music_keep(&g_music, g_note + (int64_t)(usual * 10000.0));
            ingame_log("sync: the song's music began %.1f ms after its note (%.1f on the whole): the chart is kept with it",
                       behind, usual);
        }
    }
    if (seek != 0) {
        /* The sound stood still for a moment (or ran on alone): the music goes on from where the chart is. */
        int moved = sound_song_move(seek);
        if (moved)
            chart_music_moved(&g_music);
        else
            chart_music_gave_up(&g_music);
        ingame_log("sync: the music was %.0f ms %s its chart: %s", seek > 0 ? seek : -seek, seek > 0 ? "behind" : "ahead of",
                   moved ? "set where the chart is" : "it could not be set, kept so");
    }
    return add;
}

/* The client's read in the count of score player `player`: its count put back first, then the frame's time. */
int64_t clock_read_count(BYTE *player)
{
    score_before_count(player);
    LARGE_INTEGER at;
    QueryPerformanceCounter(&at);
    /* When the frame under way is due, where openDMT3's clock paces the frames (0: where the client's own does, and on
     * another thread than the game's: the time now). */
    int in_time;
    int64_t due = g_now_only ? 0 : frame_due(&in_time);
    /* Frames that come too late for their ticks go out as they are done: no tick is theirs, so each counts the time now
     * (a tick's time moves on by one refresh however long the frame took). */
    int64_t frame = chart_clock_frame(&g_frames, at.QuadPart, due && in_time ? due : 0, g_freq);
    int64_t t = counter_units(frame, g_freq) + g_from - clock_held_total();
    if (g_follow && due) {
        int64_t add = keep_with_music(t, frame);
        if (add) {
            taken_off(clock_held_total() - add);
            t += add;
        }
    }
    g_player = player;
    g_last = t;
    return t;
}

/* openDMT3's read, which the client's jumps to: EDX:EAX = the time, every other register and the flags as they were. */
__attribute__((naked)) void clock_score_read(void)
{
    __asm__(
        /* The flags and ECX kept for the caller: the functions below keep every other register but EDX:EAX themselves. */
        "    pushfl\n"
        "    pushl %ecx\n"
        /* Called from the score's count (the caller's return address, above the two just kept): the score player, still in
         * ECX, handed over as the C function's one argument. */
        "    movl 8(%esp), %eax\n"
        "    cmpl _g_clock_count_return, %eax\n"
        "    jne 1f\n"
        "    pushl %ecx\n"
        "    call _clock_read_count\n"
        "    addl $4, %esp\n"
        "    jmp 2f\n"
        "1:  call _clock_read_now\n"
        "2:  popl %ecx\n"
        "    popfl\n"
        "    ret\n");
}

/* The interrupt time from Windows' shared page, as Windows reads it. */
static int64_t interrupt_now(void)
{
    /* The shared page's interrupt time: its first high word, the low word, the second high word, until they agree. */
    volatile const LONG *high1 = (const LONG *)0x7ffe000c, *high2 = (const LONG *)0x7ffe0010;
    volatile const ULONG *low = (const ULONG *)0x7ffe0008;
    for (;;) {
        LONG h = *high1;
        ULONG l = *low;
        if (h == *high2)
            return ((int64_t)h << 32) | l;
    }
}

int64_t clock_held_total(void)
{
    /* Its first high word, its low word, then its second high word, again until the two agree. */
    for (;;) {
        LONG h = g_clock_held_high1;
        ULONG l = g_clock_held_low;
        if (h == g_clock_held_high2)
            return ((int64_t)h << 32) | l;
    }
}

void clock_held(int64_t held)
{
    /* Nothing held (or a clock gone back): nothing to add. */
    if (held > 0)
        taken_off(clock_held_total() + held);
}

/* Where the time starts from: the interrupt time now, beside the counter (once). */
static void set_beside(void)
{
    LARGE_INTEGER rate, at;
    if (g_freq)
        return;
    QueryPerformanceFrequency(&rate);
    QueryPerformanceCounter(&at);
    g_from = interrupt_now() - counter_units(at.QuadPart, rate.QuadPart);
    g_freq = rate.QuadPart;
}

int clock_turn(void *at)
{
    BYTE *p = at;
    set_beside();
    /* The jump to openDMT3's read: E9 and its distance from the next instruction. */
    BYTE jump[5] = {0xe9};
    LONG rel = (LONG)((BYTE *)(void *)clock_score_read - (p + 5));
    memcpy(jump + 1, &rel, 4);
    /* Its bytes committed and readable (a client laid out otherwise may have nothing there). */
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery(p, &info, sizeof info) || info.State != MEM_COMMIT ||
        (info.Protect & (PAGE_NOACCESS | PAGE_GUARD)) ||
        (BYTE *)info.BaseAddress + info.RegionSize < p + sizeof CLOCK_BYTES)
        return CLOCK_LEFT;
    /* Turned already (a second device, a reset): nothing to do. */
    if (!memcmp(p, jump, sizeof jump))
        return CLOCK_TURNED;
    /* Anything but the read measured: left as it is. */
    if (memcmp(p, CLOCK_BYTES, sizeof CLOCK_BYTES))
        return CLOCK_LEFT;
    DWORD old;
    if (!VirtualProtect(p, sizeof jump, PAGE_EXECUTE_READWRITE, &old))
        return CLOCK_LEFT;
    memcpy(p, jump, sizeof jump);
    VirtualProtect(p, sizeof jump, old, &old);
    FlushInstructionCache(GetCurrentProcess(), p, sizeof jump);
    return CLOCK_TURNED;
}

void clock_attach(int own_clock, int follow_music)
{
    /* Once a process: a device made again or reset finds it turned and says nothing more. */
    static int said;
    int turned = clock_turn((void *)CLOCK_READ);
    if (said)
        return;
    said = 1;
    char v[8];
    g_now_only = GetEnvironmentVariableA("OPENDMT3_CHART_CLOCK", v, sizeof v) > 0 && !lstrcmpiA(v, "now");
    g_follow = follow_music && !g_now_only;
    /* The count as measured: its read gets the frame's time. Another build's is left with the time now. */
    if (turned == CLOCK_TURNED && game_readable(COUNT, sizeof COUNT_BYTES) &&
        !memcmp((const void *)COUNT, COUNT_BYTES, sizeof COUNT_BYTES))
        g_clock_count_return = COUNT_RETURN;
    if (turned == CLOCK_TURNED)
        ingame_log("clock: the score's clock read turned to openDMT3's: a hold holds the chart with the music, %s%s",
                   g_clock_count_return && own_clock && !g_now_only ? "each frame counts its own time"
                                                       : "each frame counts the time it is made at",
                   g_clock_count_return && g_follow ? ", and the chart is kept with its music" : "");
    else
        ingame_log("clock: the score's clock read is not where it was measured: left alone (a hold lets the chart run "
                   "on as before)");
}
