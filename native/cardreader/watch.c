/*
 * The watch (measuring only: nothing here runs unless OPENDMT3_WATCH names a file, never set by the launcher): values
 * in the game's memory written into that file, a row a frame at each of the game's presents, so a sequence the game
 * steps (a countdown, an animation's step, a fade, a tally) can be timed against the frames and the clock at any rate
 * (the native rate's inventory). The values are named by OPENDMT3_WATCH_ITEMS (logic.c watch_parse: a fixed address,
 * then steps through pointers, each object's table checked when asked); a value whose chain meets memory that cannot
 * be read, a null pointer or another table is left empty in its row.
 *
 * Rows: "frame,ms,NAME,..." with the frame's number (ingame_frame, before this present counts it) and the milliseconds
 * since the watch began on the counter. game_read and its kin (ingame.h) read the game's memory safely for the watch
 * and for the layer's other readers of it, on the game's thread.
 */
#include "ingame.h"

#include <stdio.h>
#include <string.h>

/* The file, the items, and the counter's frequency and start. */
static FILE *g_file;
static WatchItem g_items[WATCH_ITEMS];
static int g_count;
static LARGE_INTEGER g_freq, g_start;
/* The last region found readable: most reads of a frame fall in it again. */
static ULONG_PTR g_ok_from, g_ok_to;

/* Whether `n` bytes at `at` are committed memory that may be read (not a guard page), by Windows' own description of
 * the region; the last such region is kept, so a frame's reads ask Windows little. */
static int readable(ULONG_PTR at, size_t n)
{
    /* Wrapping past the top of the address space is never readable. */
    if (at + n < at)
        return 0;
    if (at >= g_ok_from && at + n <= g_ok_to)
        return 1;
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery((void *)at, &info, sizeof info) || info.State != MEM_COMMIT)
        return 0;
    /* Readable kinds of page only, never a guard page or one with no access. */
    DWORD p = info.Protect & 0xff;
    if ((info.Protect & PAGE_GUARD) || !(p == PAGE_READONLY || p == PAGE_READWRITE || p == PAGE_WRITECOPY ||
                                         p == PAGE_EXECUTE_READ || p == PAGE_EXECUTE_READWRITE ||
                                         p == PAGE_EXECUTE_WRITECOPY))
        return 0;
    ULONG_PTR from = (ULONG_PTR)info.BaseAddress, to = from + info.RegionSize;
    /* A read across two regions: the rest asked of the next one (that one is then the region kept). */
    if (at + n > to)
        return readable(to, at + n - to);
    g_ok_from = from;
    g_ok_to = to;
    return 1;
}

int game_readable(ULONG_PTR at, size_t n)
{
    return readable(at, n);
}

void game_read_forget(void)
{
    /* The next read asks Windows again (memory may have been let go since the last frame). */
    g_ok_from = g_ok_to = 0;
}

int game_read(ULONG_PTR at, void *out, size_t n)
{
    /* Copied only when every byte may be read; the game's thread is ours here, so the memory holds still. */
    if (!at || !readable(at, n))
        return 0;
    memcpy(out, (const void *)at, n);
    return 1;
}

/* The address an item's chain ends at, or 0 when it meets a null pointer, unreadable memory or another table. */
static ULONG_PTR chain_end(const WatchItem *it)
{
    ULONG_PTR at = it->base;
    for (int s = 0; s < it->steps; s++) {
        uint32_t p, table;
        /* The pointer at the address so far. */
        if (!game_read(at, &p, 4) || !p)
            return 0;
        /* Its object's table, when one is asked for. */
        if (it->table[s] && (!game_read(p, &table, 4) || table != it->table[s]))
            return 0;
        at = (ULONG_PTR)p + it->off[s];
    }
    return at;
}

void watch_attach(void)
{
    /* Once a process, and only when asked: a file and items that read as described. */
    static int done;
    if (done)
        return;
    done = 1;
    /* Room for WATCH_ITEMS items of a few steps each. */
    char path[MAX_PATH], items[4096];
    DWORD got = GetEnvironmentVariableA("OPENDMT3_WATCH", path, sizeof path);
    if (!got || got >= sizeof path)
        return;
    DWORD got_items = GetEnvironmentVariableA("OPENDMT3_WATCH_ITEMS", items, sizeof items);
    if (!got_items || got_items >= sizeof items) {
        ingame_log("watch: no items (OPENDMT3_WATCH_ITEMS): nothing watched");
        return;
    }
    g_count = watch_parse(items, g_items, WATCH_ITEMS);
    if (g_count <= 0) {
        ingame_log("watch: the items are not as described (logic.h watch_parse): nothing watched");
        return;
    }
    g_file = fopen(path, "w");
    if (!g_file) {
        ingame_log("watch: %s could not be written: nothing watched", path);
        return;
    }
    QueryPerformanceFrequency(&g_freq);
    QueryPerformanceCounter(&g_start);
    /* The header: the frame, the time, then each item's name. */
    fputs("frame,ms", g_file);
    for (int i = 0; i < g_count; i++)
        fprintf(g_file, ",%s", g_items[i].name);
    fputc('\n', g_file);
    ingame_log("watch: %d values a frame into %s (measuring)", g_count, path);
}

void watch_frame(long frame)
{
    if (!g_file)
        return;
    /* A frame's reads start from Windows' own description again. */
    game_read_forget();
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    /* The milliseconds since the watch began, from the counter's whole difference (logic.c counter_ms_since). */
    double ms = counter_ms_since(now.QuadPart, g_start.QuadPart, g_freq.QuadPart);
    fprintf(g_file, "%ld,%.3f", frame, ms);
    for (int i = 0; i < g_count; i++) {
        BYTE value[8];
        char text[48] = "";
        ULONG_PTR at = chain_end(&g_items[i]);
        /* Read when the chain held; empty otherwise. */
        if (at && game_read(at, value, (size_t)watch_size(g_items[i].type)))
            watch_format(g_items[i].type, value, text, sizeof text);
        fprintf(g_file, ",%s", text);
    }
    fputc('\n', g_file);
    /* Flushed every ten rows, so a run cut short (its container taken down) keeps nearly all. */
    if (frame % 10 == 0)
        fflush(g_file);
}
