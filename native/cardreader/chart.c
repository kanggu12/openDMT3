/*
 * Another chart for the score to load, to measure the smooth line's sums on charts of other tempos (ingame.h
 * chart_attach). Measuring only: nothing here runs unless OPENDMT3_CHART names a chart (never set by the launcher).
 *
 * The client's score player loads its chart through a method of its table (the entry 0x18 bytes into it, called by
 * CScorePlayerBase's load with the chart's path in the game's packs). With the variable set, that entry is turned to
 * ours, only when it holds the method it held in the build measured: the first OPENDMT3_CHART_SKIP loads (1 unless
 * given: the guest's tutorial) go as the game asks, every later one loads the chart named in place of the game's, and
 * each load is said in the log with the path it took. The song's own music plays as ever: only the chart's notes,
 * tempo and line follow the chart named.
 */
#include "ingame.h"

#include <stdlib.h>
#include <string.h>

/* The score player's table entry for loading its chart, and the method it holds in the build measured. */
#define LOAD_ENTRY 0x007689f4
#define LOAD_METHOD 0x00530590

typedef char(__fastcall *LoadFn)(void *self, void *unused, const char *path);
static LoadFn g_load_real;
/* The chart named, the loads to leave as they are, and the loads seen. */
static char g_chart[MAX_PATH];
static long g_skip = 1;
static volatile LONG g_loads;

static char __fastcall our_load(void *self, void *unused, const char *path)
{
    LONG n = InterlockedIncrement(&g_loads);
    const char *take = n > g_skip ? g_chart : path;
    char ok = g_load_real(self, unused, take);
    ingame_log("chart: load %ld: %s%s (%s)", (long)n, take, take == path ? "" : " in place of the game's",
               ok ? "loaded" : "not loaded");
    return ok;
}

void chart_attach(void)
{
    /* Once a process, and only when asked. */
    static int done;
    DWORD got = GetEnvironmentVariableA("OPENDMT3_CHART", g_chart, sizeof g_chart);
    if (done || !got || got >= sizeof g_chart)
        return;
    done = 1;
    char skip[16];
    if (GetEnvironmentVariableA("OPENDMT3_CHART_SKIP", skip, sizeof skip) > 0)
        g_skip = atol(skip);
    void **entry = (void **)LOAD_ENTRY;
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery(entry, &info, sizeof info) || info.State != MEM_COMMIT || *entry != (void *)LOAD_METHOD) {
        ingame_log("chart: the score player is not where it was measured: no chart in place of the game's");
        return;
    }
    g_load_real = (LoadFn)(void *)LOAD_METHOD;
    void *ours = (void *)our_load;
    DWORD old;
    /* The table is read only: writable for the one write, then as it was. */
    if (!VirtualProtect(entry, sizeof *entry, PAGE_READWRITE, &old))
        return;
    *entry = ours;
    VirtualProtect(entry, sizeof *entry, old, &old);
    ingame_log("chart: the loads after the first %ld take another chart (measuring)", g_skip);
}
