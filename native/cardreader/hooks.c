/*
 * The game's imports turned to ours, from inside its own process (ingame.h).
 *
 * The game imports DirectSoundCreate8, Direct3DCreate9, GetKeyboardState and GetCursorPos by name. Their slots in its
 * import table hold the real functions' addresses once Windows has loaded it; each slot holding one of those addresses
 * gets ours instead, which call the real one:
 *   - DirectSoundCreate8 (and DirectSoundCreate): the sound device the launcher chose instead of Windows' default
 *     output, or the default when none was chosen or the chosen one is gone;
 *   - Direct3DCreate9: its object's CreateDevice, whose device's Present counts frames (into the log every two
 *     seconds, the chip twice a second) and, with even pacing, holds them to 60.0 a second by openDMT3's clock in
 *     place of the client's own steps (led by a song's music while one plays, with the music lock, and kept in the
 *     middle of a display refresh with VSync on); it keeps at most one frame queued ahead of the GPU, steps the
 *     post-process chain down when the chain makes frames late, and holds the game still while the menu or the
 *     question is open during a song; the device's window is the game's, where the layer goes;
 *   - GetKeyboardState: the game reads every key and the mouse's buttons with it once a frame, so while the menu or
 *     the question is up it sees nothing pressed (logic.c hold_keys);
 *   - GetCursorPos: in the client with the display fix, the point it reads is turned so that the game pixel it finds is
 *     the one under the pointer in the picture as the chain placed it (the game's pointer, below);
 *   - GetActiveWindow: the game asks for it at the start of every frame, so the methods openDMT3 put in Direct3D's
 *     tables are looked at there and put back if Direct3D filled a table in again (methods.c).
 */
#include "ingame.h"
#include "logfile.h"
#include "methods.h"
#include "postmath.h"
#include "video.h"

/* initguid.h first: this file then holds DSDEVID_DefaultPlayback itself, with no import library for it. */
#include <initguid.h>
/* mmsystem.h: the wave format dsound.h uses, left out by the lean windows.h. */
#include <mmsystem.h>
#include <d3d9.h>
#include <dsound.h>
/* After d3d9.h with initguid.h: the recorder's counts (replay.h names Direct3D's types). */
#include "replay.h"
#include <stdarg.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

Settings g_settings;
HMODULE g_module;
int g_keys_waiting;

/* The real functions, found in the modules the game already loaded. */
typedef HRESULT(WINAPI *DsCreate8)(LPCGUID, LPDIRECTSOUND8 *, LPUNKNOWN);
typedef HRESULT(WINAPI *DsCreate)(LPCGUID, LPDIRECTSOUND *, LPUNKNOWN);
typedef IDirect3D9 *(WINAPI *D3dCreate)(UINT);
typedef BOOL(WINAPI *KeysGet)(PBYTE);
static DsCreate8 real_ds8;
static DsCreate real_ds;
static D3dCreate real_d3d;
static KeysGet real_keys;
/* The Direct3D methods replaced in their tables. */
typedef HRESULT(STDMETHODCALLTYPE *CreateDeviceFn)(IDirect3D9 *, UINT, D3DDEVTYPE, HWND, DWORD,
                                                   D3DPRESENT_PARAMETERS *, IDirect3DDevice9 **);
typedef HRESULT(STDMETHODCALLTYPE *PresentFn)(IDirect3DDevice9 *, const RECT *, const RECT *, HWND, const RGNDATA *);
typedef HRESULT(STDMETHODCALLTYPE *ResetFn)(IDirect3DDevice9 *, D3DPRESENT_PARAMETERS *);
static CreateDeviceFn real_create_device;
static PresentFn real_present;
static ResetFn real_reset;
/* Whether the import slots were turned (DllMain may come before they are bound; the card reader tries again). */
static int g_hooked;
/* The game's own present parameters, as it last made or reset its device with them (the flip model's own resets, for a
 * window that changed size, ask with them as the game would). */
static D3DPRESENT_PARAMETERS g_game_params;
static int g_have_params;

/* ------------------------------------------------------------------------------------------------------- log */

int ingame_beside(const WCHAR *name, WCHAR *out, size_t room)
{
    /* The DLL's own path, wide: openDMT3's folder may have letters outside the ANSI code page. */
    DWORD n = GetModuleFileNameW(g_module, out, (DWORD)room);
    WCHAR *slash = n && n < room ? wcsrchr(out, L'\\') : NULL;
    /* Room for the name after the folder's backslash. */
    if (!slash || (size_t)(slash + 1 - out) + wcslen(name) + 1 > room)
        return 0;
    wcscpy(slash + 1, name);
    return 1;
}

void ingame_log(const char *fmt, ...)
{
    /* Whether there is a log, from its variable read at the first line (the environment is the process's own from its
     * start): 0 not read yet, 1 a file to write, -1 none. With none, a player's normal case, a line costs this one
     * read: no lock, no call into Windows (each line read the variable again before). */
    static volatile LONG state;
    /* The file's path once read, and its handle, kept open from the first line on (logfile.c: opened and closed for
     * each line, the counter's lines every two seconds cost their frame 2.3 to 5.4 ms under Wine, after its tick). */
    static WCHAR path[MAX_PATH * 4];
    static LogFile file;
    /* One line at a time from any thread (the sound engine's period is said from a thread of its own, engine.c), each
     * written whole at the file's end. */
    static SRWLOCK lock = SRWLOCK_INIT;
    if (state < 0)
        return;
    AcquireSRWLockExclusive(&lock);
    if (!state) {
        /* No variable: no log. A value too long for the buffer is not a path to open (logfile_variable). */
        int got = logfile_variable(L"OPENDMT3_INGAME_LOG", path, MAX_PATH * 4);
        /* Set to nothing: the default name beside the DLL (openDMT3's folder; the game folder is only read). Windows
         * answers an empty value as it answers none, so this name was never reached before (logfile_variable). */
        if (got == LOG_DEFAULT && !ingame_beside(L"openDMT3-ingame.log", path, MAX_PATH * 4))
            got = LOG_UNSET;
        /* Read without the lock only to leave at once when there is no log; the path itself is read under it. */
        state = got == LOG_UNSET ? -1 : 1;
    }
    if (state > 0) {
        va_list ap;
        va_start(ap, fmt);
        /* The time since Windows started, in milliseconds: enough to order the lines and measure between them. */
        logfile_line(&file, path, (unsigned long)GetTickCount(), fmt, ap);
        va_end(ap);
    }
    ReleaseSRWLockExclusive(&lock);
}

/* ---------------------------------------------------------------------------------------------- the import table */

/* Put `ours` in every import slot of `module` that holds `real`; how many were changed (files.c turns the client's
 * file calls with it too). */
int ingame_patch_imports(HMODULE module, void *real, void *ours)
{
    if (!module || !real)
        return 0;
    BYTE *base = (BYTE *)module;
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)base;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(base + dos->e_lfanew);
    IMAGE_DATA_DIRECTORY dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!dir.VirtualAddress)
        return 0;
    int changed = 0;
    /* Each imported library's descriptor, until the empty one that ends the list. */
    for (IMAGE_IMPORT_DESCRIPTOR *d = (IMAGE_IMPORT_DESCRIPTOR *)(base + dir.VirtualAddress); d->Name; d++) {
        /* FirstThunk: the slots the loader filled with the real addresses (the game calls through them). */
        for (IMAGE_THUNK_DATA *t = (IMAGE_THUNK_DATA *)(base + d->FirstThunk); t->u1.Function; t++) {
            if ((void *)t->u1.Function != real)
                continue;
            DWORD old;
            /* The slots are in read-only memory: writable for the one write, then as they were. */
            if (VirtualProtect(&t->u1.Function, sizeof t->u1.Function, PAGE_READWRITE, &old)) {
                t->u1.Function = (ULONG_PTR)ours;
                VirtualProtect(&t->u1.Function, sizeof t->u1.Function, old, &old);
                changed++;
            }
        }
    }
    return changed;
}

/* Put `ours` in entry `index` of a COM object's method table; the method that was there. The entry is watched from
 * then on (methods.c), under `name`. */
static void *patch_method(void *object, int index, void *ours, const char *name)
{
    void **table = *(void ***)object;
    void *was = table[index];
    /* Already ours (a second device of the same kind shares the table): nothing to do. */
    if (was == ours)
        return NULL;
    DWORD old;
    if (!VirtualProtect(&table[index], sizeof(void *), PAGE_READWRITE, &old))
        return NULL;
    table[index] = ours;
    VirtualProtect(&table[index], sizeof(void *), old, &old);
    /* Looked at every frame, and put back if Direct3D fills its table in again. */
    methods_watch(&table[index], ours, name, index);
    return was;
}

/* ------------------------------------------------------------------------------------------------- the sound */

/* The device the launcher chose, as Windows' GUID structure (only when one was chosen). */
static GUID chosen_device(void)
{
    GUID g;
    memcpy(&g, g_settings.device, sizeof g);
    return g;
}

/* Whether the game asked for Windows' default output (the only request the choice replaces). */
static int asks_default(LPCGUID dev)
{
    return !dev || IsEqualGUID(dev, &DSDEVID_DefaultPlayback);
}

/* The launcher's note of the run's sound, its first line (engine.c adds the engine's period after it): the Mixer
 * chosen, the one that plays, the device the launcher chose (its GUID, all 0 for Windows' default output: the launcher
 * shows the line beside that choice only), and when OpenAL Soft was chosen and did not open, which step failed with its
 * error. Written once the game's DirectSound object is open; once a process: the game opens its sound once. */
static void mixer_note(int played, const char *failed, unsigned long hr)
{
    static LONG written;
    if (InterlockedExchange(&written, 1))
        return;
    char line[200], device[39];
    format_guid(g_settings.device, device);
    snprintf(line, sizeof line, "mixer chosen=%s played=%s output=%s device=%s failed=%s hr=0x%08lx",
             SOUND_PATH_NAMES[g_settings.sound_path], SOUND_PATH_NAMES[played],
             g_settings.has_device ? "chosen" : "default", device, failed ? failed : "-", hr);
    sound_note(line, 1);
}

static HRESULT WINAPI our_ds8(LPCGUID dev, LPDIRECTSOUND8 *out, LPUNKNOWN outer)
{
    /* The player's sound values, and the last stage of the sound in place before any mixer opens its stream. */
    soundset_start();
    mix_install();
    char text[39];
    format_guid(g_settings.device, text);
    /* The launcher's Mixer through OpenAL Soft (openal.c): DSOAL's DirectSound on the same device, its objects
     * followed as Windows' own are; Windows' own below when it fails in any way. */
    const char *failed = NULL;
    unsigned long why = 0;
    if (g_settings.sound_path != SOUND_PATH_DIRECTSOUND && out && !outer && asks_default(dev)) {
        GUID g = chosen_device();
        void *object = openal_create(g_settings.has_device ? &g : NULL,
                                     g_settings.sound_path == SOUND_PATH_OPENAL_EXCLUSIVE, &failed, &why);
        if (object) {
            *out = (LPDIRECTSOUND8)object;
            ingame_log("sound: opened %s through OpenAL Soft at frame %ld",
                       g_settings.has_device ? text : "Windows' default output", ingame_frame());
            mixer_note(g_settings.sound_path, NULL, 0);
            sound_attach(object);
            /* In shared mode its stream goes through Windows' engine, whose shortest period helps it too; in
             * exclusive mode the engine is not on the way. */
            if (g_settings.sound_path == SOUND_PATH_OPENAL)
                engine_start(g_settings.has_device ? g_settings.device : NULL);
            return DS_OK;
        }
    } else if (g_settings.sound_path != SOUND_PATH_DIRECTSOUND) {
        /* Chosen, but the game asked for a device of its own (or an aggregate): Windows' own is what it asked for. */
        failed = "not-default";
    }
    if (g_settings.has_device && asks_default(dev)) {
        GUID g = chosen_device();
        HRESULT hr = real_ds8(&g, out, outer);
        if (SUCCEEDED(hr)) {
            ingame_log("sound: opened the chosen device %s at frame %ld", text, ingame_frame());
            /* Windows' own DirectSound plays (chosen, or OpenAL Soft's failure said with it). */
            mixer_note(SOUND_PATH_DIRECTSOUND, failed, why);
            sound_attach(out ? *out : NULL);
            /* The sound engine's shortest period on that device, while the game runs (engine.c). */
            engine_start(g_settings.device);
            return hr;
        }
        /* Gone (unplugged, turned off in Windows): the default output, as the launcher's Sound page says. */
        ingame_log("sound: the chosen device %s did not open (0x%08lx): Windows' default output", text,
                   (unsigned long)hr);
    }
    HRESULT hr = real_ds8(dev, out, outer);
    ingame_log("sound: opened Windows' default output (0x%08lx) at frame %ld", (unsigned long)hr, ingame_frame());
    if (SUCCEEDED(hr)) {
        /* Windows' own DirectSound plays here too. */
        mixer_note(SOUND_PATH_DIRECTSOUND, failed, why);
        sound_attach(out ? *out : NULL);
        /* The game asked for the default output itself only when it named no other device: then that one's period. */
        if (asks_default(dev))
            engine_start(NULL);
    }
    return hr;
}

static HRESULT WINAPI our_ds(LPCGUID dev, LPDIRECTSOUND *out, LPUNKNOWN outer)
{
    /* As for DirectSoundCreate8. */
    soundset_start();
    mix_install();
    char text[39];
    format_guid(g_settings.device, text);
    /* The older call takes no Mixer: Windows' own DirectSound plays (the game imports DirectSoundCreate8). */
    const char *failed = g_settings.sound_path != SOUND_PATH_DIRECTSOUND ? "old-call" : NULL;
    if (g_settings.has_device && asks_default(dev)) {
        GUID g = chosen_device();
        HRESULT hr = real_ds(&g, out, outer);
        if (SUCCEEDED(hr)) {
            ingame_log("sound: opened the chosen device %s", text);
            mixer_note(SOUND_PATH_DIRECTSOUND, failed, 0);
            /* The sound engine's shortest period on that device, as for DirectSoundCreate8 (engine.c). */
            engine_start(g_settings.device);
            return hr;
        }
        ingame_log("sound: the chosen device %s did not open (0x%08lx): Windows' default output", text,
                   (unsigned long)hr);
    }
    HRESULT hr = real_ds(dev, out, outer);
    ingame_log("sound: opened Windows' default output (0x%08lx)", (unsigned long)hr);
    if (SUCCEEDED(hr))
        mixer_note(SOUND_PATH_DIRECTSOUND, failed, 0);
    /* Windows' default output's period, when that is what the game asked for. */
    if (SUCCEEDED(hr) && asks_default(dev))
        engine_start(NULL);
    return hr;
}

/* ------------------------------------------------------------------------------------------------ the picture */

/* Whether the game's present waits for the display, the frame clock (even pacing only), and the counter's clock. */
static Pacer g_pacer;
static int g_vsync = 1;
static LARGE_INTEGER g_frequency;
/* The frame counter over two seconds: frames, the time between them (sum, sum of squares, longest), and the time
 * openDMT3's own code took in them (sum, longest), all in counter ticks. */
static LONG g_frames;
/* The frame lengths measured in those two seconds: one a frame, the frame that crosses into a new two seconds
 * included (it carries the log's own writing, so a slow one there is seen like any other). */
static LONG g_gaps;
static LONGLONG g_count_from, g_last_frame, g_gap_sum, g_gap_max, g_layer_sum, g_layer_max;
static double g_gap_squares;
/* The frames' lengths in quarter milliseconds (the last bucket holds every longer one): their slowest 1 % and the share
 * of frames over 20 ms (a frame that missed its 60 a second turn by more than a display refresh). */
#define BUCKETS 400
static LONG g_buckets[BUCKETS];
/* The chip's numbers: refreshed twice a second. */
static LONGLONG g_chip_from;
static LONG g_chip_frames;
/* The client's own limiter was taken out (even pacing): openDMT3's clock holds the game at 60. */
static int g_own_clock;
/* The rate openDMT3's clock runs at now: 60, or with the native rate the display's refresh while a song state runs
 * (native.c native_frame), in whole hertz and as exactly as the display's signal gives it (119.88 where 119 is the
 * mode's), the pacer's period and the music lock's frames from the exact one. */
static int g_rate_now = GAME_FPS;
static double g_rate_exact = GAME_FPS;
/* The rate the frame now going out ran at (its period set at the frame before's switch): the safety net judges its
 * length by it (native_switch sets it before the next frame's rate). */
static double g_rate_due = GAME_FPS;
/* The music lock over the game's songs: the song it follows (the frame its music started at), that song's own start
 * kept through resets, and the lock's readings (logic.c SongLock; at first as song_lock_start leaves it: no song). */
static SongLock g_song = {-1, 0.0, 1, 0, {0.0, 0}, 0};
/* The music lock's song timed at the rates its frames ran at (the native rate changes the clock's between states): the
 * song timed (the frame its music started at; -1: none yet), the ms of its frames up to g_song_from (moved on at each
 * change of rate, native_switch), and its frames after that at the rate now. */
static long g_song_timed = -1, g_song_from;
static double g_song_before_ms;
/* Catching up with the music where the display takes no frame sooner than its refresh (logic.h CatchUp): the song's
 * catch-up, which goes on through a reset with the song (its frames too late kept); the recent frames' work on the
 * processor and their chain's time on the GPU, each kept as the just-in-time clock keeps its own work (jit_frame,
 * jit_work) whether or not frames start just in time; the next frame to be left unshown, as the lock's reading planned
 * it; while the frame after one left unshown is on its way, the refresh it must go out before (logic.c
 * catchup_deadline), and the event query its picture is waited for by. */
static CatchUp g_catch;
static JitClock g_work, g_work_gpu;
static int g_skip_next, g_after_skip;
static LONGLONG g_skip_deadline;
static IDirect3DQuery9 *g_skip_done;
/* The display's refresh in counter ticks (VSync on; 0: not known), for the display lock; whether the display lock's last
 * reading of the raster position came (GetRasterStatus answered). */
static LONGLONG g_refresh_ticks;
static int g_refresh_hz, g_display_h, g_phase_ok;
/* The display's refresh as its mode gives it with openDMT3's clock, VSync on or off (0: not known): the native rate's
 * (the clock paces the frames either way; only the display lock and what keeps to it need VSync); and as exactly as the
 * signal on its cable gives it (logic.c display_rate_exact; the mode's whole hertz where none is read). */
static int g_mode_hz;
static double g_mode_exact;
/* Measuring only: the rate OPENDMT3_REFRESH gave a virtual screen, its own refreshes' (OPENDMT3_VBLANK=wait) whatever the
 * frames are paced at (OPENDMT3_REFRESH_EXACT=off paces them at its whole hertz, as before the exact rate). */
static double g_virtual_hz;
/* Where in their refresh the ticks fell over the counter's two seconds (the display lock's own reading, for its line). */
static double g_phase_min = 2, g_phase_max = -1;
/* At most one frame queued: an event query after each present, waited for before the next (OPENDMT3_QUEUE=deep,
 * measuring only, turns it off to compare). */
static IDirect3DQuery9 *g_frame_done;
static int g_frame_done_issued, g_queue_deep, g_queue_checked;
/* The safety net over the post-process chain. */
static Guard g_guard;
/* Each frame started just in time (logic.h JitClock, even pacing only): the clock; the event query that says this
 * frame's picture is done on the GPU; when the game got control back for this frame (0: not known, as after a reset);
 * whether that start was held back by the clock. OPENDMT3_JIT=off (measuring only, to compare) starts every frame at
 * once, as before. */
static JitClock g_jit;
static IDirect3DQuery9 *g_ready;
static LONGLONG g_frame_start;
static int g_started_late, g_jit_off = -1;
/* The counter's two seconds of it: frames held back, those whose picture was not done by their tick (and of those, the
 * ones held back), and the lead's and the work's sums over the frames held back (ticks); over every frame measured, the
 * work's sum and its share on the processor (up to the wait for the GPU: the GPU's own finishing is the rest), and how
 * many were measured. */
static LONG g_jit_held, g_jit_missed, g_jit_missed_held, g_jit_measured;
static LONGLONG g_jit_lead_sum, g_jit_work_sum, g_jit_all_sum, g_jit_cpu_sum;

/* The client's own frame limiter: the PC build's patch section holds every frame at 17, 17 and 16 ms (timeGetTime and
 * Sleep(1)), entered by a jump written over the first instruction of the game's per-frame function at 0x455430. Taken
 * out (that function's own first bytes put back) for even pacing, where openDMT3's clock holds the same 60 frames a
 * second, and for the measurement of whether the game's speed follows its frame rate (OPENDMT3_INGAME_UNLOCK, with no
 * clock of ours). Only when the bytes are exactly those measured; returns whether it was taken out. */
static int take_out_limiter(void)
{
    BYTE *at = (BYTE *)0x455430;
    /* The jump to the limiter (e9 63 d9 a0 19) and the nop after it, exactly, or nothing is touched. */
    static const BYTE jump[6] = {0xe9, 0x63, 0xd9, 0xa0, 0x19, 0x90};
    static const BYTE prologue[6] = {0x55, 0x8b, 0xec, 0x83, 0xec, 0x0c};
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery(at, &info, sizeof info) || info.State != MEM_COMMIT || memcmp(at, jump, 6)) {
        ingame_log("pacing: the client's limiter is not where it was measured; its own steps stay");
        return 0;
    }
    DWORD old;
    if (!VirtualProtect(at, 6, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    memcpy(at, prologue, 6);
    VirtualProtect(at, 6, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 6);
    return 1;
}

/* Whether frames behind a song's music may catch up by frames left unshown: OPENDMT3_CATCHUP=off (measuring only, to
 * compare) keeps the lock as before, every step taken and nothing left unshown. */
static int g_catchup_off = -1;
static int catchup_wanted(void)
{
    if (g_catchup_off < 0) {
        /* Read once; a value too long for the buffer (GetEnvironmentVariableA then writes nothing) is not "off". */
        char v[8] = "";
        DWORD got = GetEnvironmentVariableA("OPENDMT3_CATCHUP", v, sizeof v);
        g_catchup_off = got > 0 && got < sizeof v && !lstrcmpiA(v, "off");
        if (g_catchup_off)
            ingame_log("pacing: frames behind the music never left unshown, every step of the lock taken (measuring)");
    }
    return !g_catchup_off;
}

/* Whether the display shows no frame sooner than its refresh (logic.h catchup_display, from the present parameters and
 * the display's mode) and its ticks are kept to its refresh: the display lock running, the raster position read at the
 * last frame. Only then is the lock's step off a tick dropped and a frame left unshown instead; a display whose raster
 * position is not read keeps the lock's steps, as before (VSync may not hold there). */
static int fixed_display(void)
{
    return catchup_wanted() && catchup_display(g_vsync, g_refresh_hz) && g_refresh_ticks && g_phase_ok;
}

/* Whether a frame goes out at each of the display's refreshes with its ticks kept to them (the native rate, the display
 * lock running): the display has no refresh sooner for a frame behind the music, and one ahead of it held back would miss
 * its own. What a song shows goes by time there, not by frames, so the music lock leaves the ticks alone: pulled to the
 * music they fell behind the refreshes for the rest of a song, and with no tick to wait for the frames went out as fast as
 * the display's queue took them, each up to three refreshes before it was seen. */
static int each_refresh(void)
{
    return g_rate_now != GAME_FPS && g_vsync && g_refresh_ticks && g_phase_ok;
}

/* What the music lock may take off the next tick, in milliseconds (none where it takes nothing: jit's slack). */
static double lock_slack_ms(void)
{
    return g_settings.music_lock && g_song.playing && !fixed_display() && !each_refresh() ? music_lock_most(&g_song.lock)
                                                                                         : 0.0;
}

/* The catch-up's line, one a catch-up (`what` it came to): how far behind the music it began, the frames left unshown
 * and over how long in the game's frames, how far behind after; the frames after them that went out too late for their
 * refresh, and the frames planned that were shown after all, when there were any. */
static void catch_up_line(const char *what)
{
    char more[192] = "";
    if (g_catch.late)
        snprintf(more, sizeof more, "; %d of the frames after them too late for their refresh", g_catch.late);
    if (g_catch.unfit)
        snprintf(more + strlen(more), sizeof more - strlen(more), "; %d frames shown after all (the next would not "
                 "have been ready before their refresh)", g_catch.unfit);
    ingame_log("pacing: %s: %.1f ms behind the music, %d frames left unshown over %.2f s, %.1f ms behind after%s", what,
               g_catch.from_ms, g_catch.skips, (double)g_catch.frames / g_rate_exact, g_catch.to_ms, more);
}

/* The song's music stopped: a catch-up still running is cut short, said in its line, and nothing more is planned to be
 * left unshown. Its frames too late are kept: should the same song go on after the gap, it leaves none unshown again
 * once it had too many (a new song starts its catch-up afresh, lock_to_music). */
static void catch_up_over(const char *why)
{
    if (g_catch.running)
        catch_up_line(why);
    int late = g_catch.late_song;
    catchup_start(&g_catch);
    g_catch.late_song = late;
    g_skip_next = 0;
}

/* Read the present parameters the game asked for: whether it waits for the display. */
static void take_parameters(const D3DPRESENT_PARAMETERS *pp)
{
    /* IMMEDIATE is VSync off; every other interval waits for the display's refresh. */
    g_vsync = pp->PresentationInterval != D3DPRESENT_INTERVAL_IMMEDIATE;
    QueryPerformanceFrequency(&g_frequency);
    /* Even pacing: exactly 60 a second by openDMT3's clock (in a song state the native rate's), VSync on or off (the
     * game's logic runs once a frame). */
    pacer_start(&g_pacer, g_frequency.QuadPart, g_own_clock ? g_rate_now : 0);
    if (g_own_clock)
        pacer_period(&g_pacer, rate_period(g_frequency.QuadPart, g_rate_exact));
    /* Frames started just in time against that clock (none without it), its loading counted again after a reset. */
    jit_start(&g_jit, g_frequency.QuadPart, g_own_clock ? g_rate_now : 0);
    /* The frames' work and their chain's GPU time for the catch-up, learned again with the device's. */
    jit_start(&g_work, g_frequency.QuadPart, g_own_clock ? g_rate_now : 0);
    jit_start(&g_work_gpu, g_frequency.QuadPart, g_own_clock ? g_rate_now : 0);
    g_frame_start = 0;
    g_started_late = 0;
    /* After a reset the lock's readings start again at the next song frame; the song it follows keeps its own start,
     * so a song going on after the reset is held where it was (the reset's stall won back, the audio offset counted
     * once), and only a new song takes a new one. */
    song_lock_pause(&g_song);
    /* Its catch-up goes on with the song (a reset's stall is won back as any is), its readings started again, its
     * frames too late kept; nothing planned or judged across the reset. */
    catchup_pause(&g_catch);
    g_skip_next = g_after_skip = 0;
    /* Said when it changes: a game that cannot reset its device asks again with the same, thousands of times a
     * second. */
    static int said = -1;
    int now = (g_vsync ? 1 : 0) | (!g_own_clock ? 0 : g_settings.music_lock ? 4 : 2);
    if (now == said)
        return;
    said = now;
    ingame_log("picture: vsync %s, pacing %s", g_vsync ? "on" : "off",
               !g_own_clock ? "the client's own"
               : g_settings.music_lock ? "even (openDMT3's clock), locked to a song's music while one plays"
                                       : "even (openDMT3's clock)");
}

/* The display's refresh in counter ticks for motion clarity's sub-frames (0: none; kept apart from the display lock's,
 * which stops by itself where the raster does not move), and the sub-frames presented and those late by more than half
 * a refresh in the counter's two seconds. */
static LONGLONG g_sub_ticks;
static LONG g_subs, g_subs_late;
/* While the flip model finds the display following the frames (a variable refresh rate): the display lock's refresh
 * it stopped, to give back when the display keeps its own refresh again (0: none stopped). */
static LONGLONG g_vrr_kept;

static void take_refresh_rate(IDirect3DDevice9 *dev);

/* ------------------------------------------------------------------------------------------ the screens' rates */

/* Windows 7's display configuration calls, looked up so this library loads where they are missing. */
typedef LONG(WINAPI *BufferSizesFn)(UINT32, UINT32 *, UINT32 *);
typedef LONG(WINAPI *QueryConfigFn)(UINT32, UINT32 *, DISPLAYCONFIG_PATH_INFO *, UINT32 *, DISPLAYCONFIG_MODE_INFO *,
                                    DISPLAYCONFIG_TOPOLOGY_ID *);
typedef LONG(WINAPI *DeviceInfoFn)(DISPLAYCONFIG_DEVICE_INFO_HEADER *);

/* The rate the cable carries to the monitor showing a screen (its GDI name, \\.\DISPLAY1): QueryDisplayConfig's
 * signal, in whole hertz rounded down as Windows gives modes (119.88 is 119), and exactly into *exact (0 where it
 * cannot be read); 0 where it cannot be read. */
static int screen_signal_hz(const WCHAR *gdi_name, double *exact)
{
    *exact = 0.0;
    static BufferSizesFn sizes;
    static QueryConfigFn query;
    static DeviceInfoFn info;
    static int looked;
    if (!looked) {
        looked = 1;
        HMODULE user = GetModuleHandleA("user32.dll");
        sizes = user ? (BufferSizesFn)(void *)GetProcAddress(user, "GetDisplayConfigBufferSizes") : NULL;
        query = user ? (QueryConfigFn)(void *)GetProcAddress(user, "QueryDisplayConfig") : NULL;
        info = user ? (DeviceInfoFn)(void *)GetProcAddress(user, "DisplayConfigGetDeviceInfo") : NULL;
    }
    if (!sizes || !query || !info)
        return 0;
    UINT32 np = 0, nm = 0;
    /* The active paths only: one a screen shown. */
    if (sizes(QDC_ONLY_ACTIVE_PATHS, &np, &nm) != ERROR_SUCCESS || !np || !nm)
        return 0;
    DISPLAYCONFIG_PATH_INFO *paths = calloc(np, sizeof *paths);
    DISPLAYCONFIG_MODE_INFO *modes = calloc(nm, sizeof *modes);
    int hz = 0;
    if (paths && modes && query(QDC_ONLY_ACTIVE_PATHS, &np, paths, &nm, modes, NULL) == ERROR_SUCCESS) {
        for (UINT32 i = 0; i < np && !hz; i++) {
            /* The path's source by its GDI name: the screen asked about. */
            DISPLAYCONFIG_SOURCE_DEVICE_NAME name;
            memset(&name, 0, sizeof name);
            name.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME;
            name.header.size = sizeof name;
            name.header.adapterId = paths[i].sourceInfo.adapterId;
            name.header.id = paths[i].sourceInfo.id;
            if (info(&name.header) != ERROR_SUCCESS || lstrcmpiW(name.viewGdiDeviceName, gdi_name))
                continue;
            /* The target's mode: the signal's own vertical rate; else the path's rate. */
            DISPLAYCONFIG_RATIONAL r = paths[i].targetInfo.refreshRate;
            UINT32 m = paths[i].targetInfo.modeInfoIdx;
            if (m < nm && modes[m].infoType == DISPLAYCONFIG_MODE_INFO_TYPE_TARGET &&
                modes[m].targetMode.targetVideoSignalInfo.vSyncFreq.Denominator)
                r = modes[m].targetMode.targetVideoSignalInfo.vSyncFreq;
            hz = r.Denominator ? (int)(r.Numerator / r.Denominator) : 0;
            *exact = r.Denominator ? (double)r.Numerator / (double)r.Denominator : 0.0;
        }
    }
    free(paths);
    free(modes);
    return hz;
}

/* The game's screen's rates (0: not known), as screens_said read them: what is said of motion clarity in the log; and
 * its signal's exact rate (the native rate's pacing). */
static int g_screen_current, g_screen_highest, g_screen_signal;
static double g_screen_exact;

/* Each screen's rates in the log, the game's screen marked (the 0.4.0 list's #9: a screen on Windows 11's dynamic
 * refresh rate gives programs 60 Hz while its monitor runs at 120 or more): the rate programs are given now, the
 * highest of its modes at its size, the rate on the cable, and whether it is dynamic. */
static void screens_said(void)
{
    HWND game = layer_window();
    HMONITOR mine = game ? MonitorFromWindow(game, MONITOR_DEFAULTTONEAREST) : NULL;
    WCHAR mine_name[CCHDEVICENAME] = L"";
    MONITORINFOEXW mi;
    mi.cbSize = sizeof mi;
    if (mine && GetMonitorInfoW(mine, (MONITORINFO *)&mi))
        lstrcpynW(mine_name, mi.szDevice, CCHDEVICENAME);
    g_screen_current = g_screen_highest = g_screen_signal = 0;
    g_screen_exact = 0.0;
    DISPLAY_DEVICEW dd;
    for (DWORD i = 0;; i++) {
        memset(&dd, 0, sizeof dd);
        dd.cb = sizeof dd;
        if (!EnumDisplayDevicesW(NULL, i, &dd, 0))
            break;
        /* Only screens on the desktop. */
        if (!(dd.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP))
            continue;
        DEVMODEW now;
        memset(&now, 0, sizeof now);
        now.dmSize = sizeof now;
        if (!EnumDisplaySettingsW(dd.DeviceName, ENUM_CURRENT_SETTINGS, &now))
            continue;
        /* The highest of its modes at its present size. */
        int highest = 0;
        DEVMODEW m;
        for (DWORD k = 0;; k++) {
            memset(&m, 0, sizeof m);
            m.dmSize = sizeof m;
            if (!EnumDisplaySettingsW(dd.DeviceName, k, &m))
                break;
            if (m.dmPelsWidth == now.dmPelsWidth && m.dmPelsHeight == now.dmPelsHeight &&
                (int)m.dmDisplayFrequency > highest)
                highest = (int)m.dmDisplayFrequency;
        }
        /* 0 and 1 stand for the hardware's default: no rate. */
        int current = now.dmDisplayFrequency > 1 ? (int)now.dmDisplayFrequency : 0;
        double exact;
        int signal = screen_signal_hz(dd.DeviceName, &exact);
        int advice = refresh_advice(current, highest, signal);
        int game_screen = mine_name[0] && !lstrcmpiW(mine_name, dd.DeviceName);
        if (game_screen) {
            g_screen_current = current;
            g_screen_highest = highest;
            g_screen_signal = signal;
            g_screen_exact = exact;
        }
        char name[64];
        WideCharToMultiByte(CP_UTF8, 0, dd.DeviceName, -1, name, sizeof name, NULL, NULL);
        ingame_log("display: screen %s%s, %lux%lu: %d Hz now, %d Hz highest at this size, %d Hz on the cable (%.3f), %s",
                   name, game_screen ? " (the game's)" : "", now.dmPelsWidth, now.dmPelsHeight, current, highest, signal,
                   exact, advice == REFRESH_DYNAMIC ? "dynamic refresh rate (programs are given the rate now)" : "fixed");
    }
}

/* The display's refresh rate, for the display lock (VSync on) and motion clarity's sub-frames: from the device's
 * display mode. */
static void take_refresh(IDirect3DDevice9 *dev)
{
    /* A new mode is judged afresh: nothing kept from before it. */
    g_vrr_kept = 0;
    /* Every screen's rates in the log (a new mode may be a new screen), the game's kept for what is said below. */
    screens_said();
    take_refresh_rate(dev);
    /* Sub-frames a refresh apart by openDMT3's clock: only with it and VSync, at the rate the display gave. */
    g_sub_ticks = g_refresh_ticks;
    strobe_refresh(g_refresh_ticks ? g_refresh_hz : 0, g_vsync);
    /* Motion clarity chosen and off on this screen though its monitor could: what of Windows' keeps it so. The rate kept
     * to stays the one programs are given (their presents wait for its refreshes, dynamic or not). */
    int advice = refresh_advice(g_screen_current, g_screen_highest, g_screen_signal);
    int could = strobe_refreshes(advice == REFRESH_DYNAMIC ? g_screen_signal : g_screen_highest);
    int strobe = g_settings.motion == MOTION_CRT || g_settings.motion == MOTION_BFI;
    if (strobe && !strobe_subframes() && could && advice == REFRESH_DYNAMIC)
        ingame_log("strobe: off: Windows' dynamic refresh rate gives programs %d Hz while the monitor runs at %d Hz "
                   "(choose %d Hz in place of Dynamic in Windows' display settings)",
                   g_screen_current, g_screen_signal, g_screen_signal);
    else if (strobe && !strobe_subframes() && could && advice == REFRESH_SET_LOWER)
        ingame_log("strobe: off: the screen is set to %d Hz, its highest at this size is %d Hz (Windows' display "
                   "settings)", g_screen_current, g_screen_highest);
}

static void take_refresh_rate(IDirect3DDevice9 *dev)
{
    D3DDISPLAYMODE mode;
    /* Not known until read (a rate from a mode before is no rate of this one's: the catch-up asks for it), nor its
     * raster position. */
    g_refresh_ticks = 0;
    g_refresh_hz = 0;
    g_mode_hz = 0;
    g_mode_exact = 0.0;
    g_phase_ok = 0;
    if (!g_own_clock || FAILED(IDirect3DDevice9_GetDisplayMode(dev, 0, &mode)))
        return;
    /* Measuring only (OPENDMT3_REFRESH, whole or not: 119.88): a rate for a display that reports none (a virtual
     * screen under Wine), given as a real one gives it: its mode's whole hertz rounded down, the exact one on its cable;
     * OPENDMT3_REFRESH_EXACT=off leaves the whole hertz alone (as before the exact rate). */
    char v[16];
    double given = 0.0;
    if (!mode.RefreshRate && GetEnvironmentVariableA("OPENDMT3_REFRESH", v, sizeof v) > 0) {
        given = atof(v);
        mode.RefreshRate = given > 0.0 ? (UINT)given : 0;
        g_virtual_hz = given;
    }
    /* The mode's rate for the native rate, VSync on or off, and the exact one from the cable's signal; the display lock
     * and what keeps to the display only with VSync (a present that does not wait for the refresh has no refresh to
     * keep to). */
    g_mode_hz = (int)mode.RefreshRate;
    int whole = GetEnvironmentVariableA("OPENDMT3_REFRESH_EXACT", v, sizeof v) > 0 && !lstrcmpiA(v, "off");
    g_mode_exact = whole ? (double)g_mode_hz : display_rate_exact(g_mode_hz, given > 0.0 ? given : g_screen_exact);
    if (!g_vsync)
        return;
    if (!mode.RefreshRate) {
        ingame_log("picture: the display reports no refresh rate: ticks not kept to it");
        return;
    }
    g_refresh_hz = (int)mode.RefreshRate;
    g_display_h = (int)mode.Height;
    g_refresh_ticks = rate_period(g_frequency.QuadPart, g_mode_exact);
    /* Each 60 a second frame spans this many refreshes (4 at 240 Hz); a rate 60 does not divide still gets the lock,
     * the frames then alternate between two counts as they must. */
    ingame_log("picture: display at %.2f Hz (its mode's %d), %.2f refreshes a frame: ticks kept mid-refresh",
               g_mode_exact, g_refresh_hz, g_mode_exact / 60.0);
    /* Locked to the music on a display that shows no frame sooner than its refresh: said once a mode, since a stall's
     * distance is won back there by frames left unshown (logic.h catchup_display). */
    if (g_settings.music_lock && catchup_wanted() && catchup_display(g_vsync, g_refresh_hz))
        ingame_log("pacing: at %d Hz with VSync no frame shows sooner than its refresh: a song's frames behind its "
                   "music catch up by frames left unshown, one in %d at most", g_refresh_hz, CATCHUP_SPACING);
}

/* Measuring only (OPENDMT3_VBLANK=wait, with OPENDMT3_REFRESH on a virtual screen that shows each present at once):
 * whether each present comes back at the display's next refresh (-1: not read yet), and that display's own refreshes,
 * at the exact rate OPENDMT3_REFRESH gives (119.88 too): when its first began (0: not yet). */
static int g_vblank_wait = -1;
static LONGLONG g_vblank_origin;

static int vblank_waits(void)
{
    if (g_vblank_wait < 0) {
        char v[8] = "";
        DWORD got = GetEnvironmentVariableA("OPENDMT3_VBLANK", v, sizeof v);
        g_vblank_wait = got > 0 && got < sizeof v && !lstrcmpiA(v, "wait");
        if (g_vblank_wait)
            ingame_log("picture: each present comes back at the display's next refresh (measuring)");
    }
    return g_vblank_wait > 0;
}

/* Measuring only (OPENDMT3_PRESENT_EVERY=N, logic.c present_handed): only every Nth of the game's frames handed to the
 * display (0: none), read once and said; -1 when unset or not a number (every frame, as ever). */
static int present_every(void)
{
    static int every = -2;
    if (every == -2) {
        char v[16] = "";
        DWORD got = GetEnvironmentVariableA("OPENDMT3_PRESENT_EVERY", v, sizeof v);
        char *end = v;
        long n = got > 0 && got < sizeof v ? strtol(v, &end, 10) : -1;
        /* Only a whole number of its own: anything else leaves every frame shown. */
        every = end != v && !*end && n >= 0 && n <= 1000000 ? (int)n : -1;
        if (every == 0)
            ingame_log("picture: no frame handed to the display, each made and timed as ever (measuring)");
        else if (every > 1)
            ingame_log("picture: one frame in %d handed to the display, the rest made and timed as ever (measuring)",
                       every);
    }
    return every;
}

/* Where in its refresh the display is now (0 its start, 1 its end; the blank at the end counts as the end), or -1;
 * measuring (OPENDMT3_VBLANK=wait), the virtual screen's own refreshes at the rate OPENDMT3_REFRESH gave it. */
static double refresh_phase(IDirect3DDevice9 *dev)
{
    double hz = g_virtual_hz > 0.0 ? g_virtual_hz : g_mode_exact;
    if (vblank_waits() && hz > 0.0) {
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        if (!g_vblank_origin)
            g_vblank_origin = now.QuadPart;
        /* The refresh's length in thousandths of the counter's ticks (whole numbers: logic.c refresh_phase_at), at the
         * virtual screen's own rate. */
        int64_t period_milli = (int64_t)((double)g_frequency.QuadPart * 1000.0 / hz + 0.5);
        return refresh_phase_at(now.QuadPart, g_vblank_origin, period_milli);
    }
    D3DRASTER_STATUS rs;
    if (!g_refresh_ticks || g_display_h <= 0 || FAILED(IDirect3DDevice9_GetRasterStatus(dev, 0, &rs)))
        return -1;
    if (rs.InVBlank)
        return 1.0;
    double phase = (double)rs.ScanLine / (double)g_display_h;
    return phase > 1.0 ? 1.0 : phase;
}

/* Whether the game's device was made with the flip model (the smooth line follows its table's kind). */
static int g_device_flip;

/* The motion clarity the native rate defers to (logic.c native_motion): the player's, while its sub-frames run. */
static int motion_running(void)
{
    return native_motion(g_settings.motion, strobe_subframes());
}

/* The game's screen's rates as Windows gives them, for the native rate's line (its step in Windows' settings). */
static const ScreenRates *screen_now(void)
{
    static ScreenRates now;
    now.now = g_screen_current;
    now.highest = g_screen_highest;
    now.signal = g_screen_signal;
    return &now;
}

/* The smooth line, on its own where the native rate does not run the songs at the display's refresh (native.c) and the
 * display has refreshes between the game's 60 frames to draw the line at (above 61 Hz, VSync on and openDMT3's clock:
 * its ticks kept to the refresh), with motion clarity off. */
static int smooth_wanted(void)
{
    return !native_on() && g_settings.motion == MOTION_OFF && g_refresh_ticks && g_refresh_hz > 61;
}

/* The game's screen's rate followed during a game (with the counter's lines, every two seconds): a window moved to
 * another screen, or a mode changed with no reset of the device, gives the native rate and the display lock the new rate
 * from the next frame on; a screen that reports no rate (a virtual one) leaves it as it is. Measuring only
 * (OPENDMT3_REFRESH_AT=SECONDS:HZ, HZ whole or not): from that many seconds after the first of these lines, the rate a
 * screen whose rate changed would report. */
static void follow_display(void)
{
    static int at_read;
    static double at_s = -1.0, at_hz;
    static LONGLONG first;
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    if (!first)
        first = now.QuadPart;
    if (!at_read) {
        at_read = 1;
        char v[32];
        if (GetEnvironmentVariableA("OPENDMT3_REFRESH_AT", v, sizeof v) > 0 && strchr(v, ':')) {
            at_s = atof(v);
            at_hz = atof(strchr(v, ':') + 1);
        }
    }
    if (!g_own_clock)
        return;
    int hz = 0;
    double exact = 0.0;
    if (at_s >= 0.0 && at_hz > 0.0) {
        /* Measuring: the changed rate once its time has come (as it is until then). */
        if ((double)(now.QuadPart - first) < at_s * (double)g_frequency.QuadPart)
            return;
        hz = (int)at_hz;
        exact = at_hz;
        /* The virtual screen's own refreshes (OPENDMT3_VBLANK=wait) at its new rate too. */
        g_virtual_hz = at_hz;
    } else {
        HWND game = layer_window();
        HMONITOR m = game ? MonitorFromWindow(game, MONITOR_DEFAULTTONEAREST) : NULL;
        MONITORINFOEXW mi;
        mi.cbSize = sizeof mi;
        DEVMODEW dm;
        memset(&dm, 0, sizeof dm);
        dm.dmSize = sizeof dm;
        if (!m || !GetMonitorInfoW(m, (MONITORINFO *)&mi) || !EnumDisplaySettingsW(mi.szDevice, ENUM_CURRENT_SETTINGS, &dm))
            return;
        /* 0 and 1 stand for the hardware's default: no rate, nothing to follow. */
        hz = dm.dmDisplayFrequency > 1 ? (int)dm.dmDisplayFrequency : 0;
        if (!hz || hz == g_mode_hz)
            return;
        /* A new whole rate: its exact one from the cable (read only then: the display configuration's calls are not
         * free). */
        double signal;
        int whole = screen_signal_hz(mi.szDevice, &signal);
        exact = display_rate_exact(hz, signal);
        /* The screen's rates the native rate's line reads (its step in Windows' settings): the new mode's. */
        g_screen_current = hz;
        if (whole > 0)
            g_screen_signal = whole;
    }
    if (hz == g_mode_hz && exact - g_mode_exact < 0.005 && g_mode_exact - exact < 0.005)
        return;
    ingame_log("display: the game's screen now at %.2f Hz (was %.2f): the native rate and the display lock follow", exact,
               g_mode_exact);
    g_mode_hz = hz;
    g_mode_exact = exact;
    /* The display lock and motion clarity's sub-frames at the new rate where they run (VSync on, a rate read before):
     * a lock stopped since (a raster that does not move) stays stopped, one kept aside for a display that follows the
     * frames stays aside, at the new rate for when it keeps its own refresh again (logic.c refresh_follow). */
    if (g_vsync && g_refresh_hz) {
        g_refresh_hz = hz;
        LONGLONG sub = refresh_follow(&g_refresh_ticks, &g_vrr_kept, rate_period(g_frequency.QuadPart, exact));
        if (sub) {
            g_sub_ticks = sub;
            strobe_refresh(hz, g_vsync);
        }
    }
    native_attach(g_mode_hz, g_mode_exact, g_own_clock, motion_running(), screen_now());
}

/* The native rate's switch (native.c), before this frame's wait: the rate the next frame runs at by the state the game
 * is in now (a song state's at the display's refresh, any other 60). A change moves the pacer's period from its next
 * tick on (the frame now due keeps its time), and the just-in-time clocks and the music lock learn the new rate
 * afresh. With the native rate off, 60. */
static void native_switch(void)
{
    /* The frame now due keeps the period the last switch set: its rate, for the safety net's judgement of it. */
    g_rate_due = g_rate_exact;
    int want = native_frame();
    if (!want)
        want = GAME_FPS;
    /* A song state's rate is the display's, as exactly as its signal gives it; 60 is 60. */
    double exact = want != GAME_FPS && g_mode_exact > 0.0 ? g_mode_exact : (double)want;
    if (want == g_rate_now && exact == g_rate_exact)
        return;
    /* The song the music lock times: its frames up to this one (due at the tick the old period set) at the old rate. */
    if (g_song_timed >= 0) {
        long f = ingame_frame() + 1;
        g_song_before_ms += (double)(f - g_song_from) * 1000.0 / g_rate_exact;
        g_song_from = f;
    }
    g_rate_now = want;
    g_rate_exact = exact;
    g_song.fps = want;
    if (!g_own_clock)
        return;
    pacer_period(&g_pacer, rate_period(g_frequency.QuadPart, exact));
    jit_start(&g_jit, g_frequency.QuadPart, want);
    jit_start(&g_work, g_frequency.QuadPart, want);
    jit_start(&g_work_gpu, g_frequency.QuadPart, want);
}

/* The music lock, before this frame's wait: how far the song's music is ahead of this frame's place in the song, at
 * the moment the frame is due; the pacer's next tick moves by the lock's step. */
static void lock_to_music(LONGLONG now)
{
    double ms;
    long started;
    if (!g_settings.music_lock || !g_own_clock || g_pacer.period <= 0 || !g_pacer.next ||
        !sound_music_position(&ms, &started)) {
        /* No song plays: the frame clock alone (the readings start again with the next song frame), and nothing left
         * unshown; a catch-up running is cut short, said in its line. */
        if (g_song.playing)
            catch_up_over("catching up cut short (the song's music stopped)");
        song_lock_pause(&g_song);
        g_skip_next = 0;
        return;
    }
    /* A new song is timed from its music's first frame (a song held and going on again keeps its time). */
    if (started != g_song_timed) {
        g_song_timed = started;
        g_song_from = started;
        g_song_before_ms = 0.0;
    }
    /* This frame is the song's frame (frames since its music started, this one included, each at the rate it ran at);
     * due at the pacer's tick. */
    double frame_ms = g_song_before_ms + (double)(ingame_frame() + 1 - g_song_from) * 1000.0 / g_rate_exact;
    double until_due = (double)(g_pacer.next - now) * 1000.0 / (double)g_frequency.QuadPart;
    double ahead = ms + (until_due > 0 ? until_due : 0) - frame_ms;
    /* The lock's step (logic.c song_lock_frame): a new song takes its first distance as its own start, a song going on
     * keeps its own. The frames stay there against the music: the audio offset holds the chart back (score.c), never
     * the frames, which do not move it. */
    int began;
    double off;
    long was = g_song.song;
    LONGLONG step = song_lock_frame(&g_song, started, ahead, g_pacer.period, &began, &off);
    if (began) {
        /* A new song's catch-up starts with nothing read (one of a song before it, with no frame between, is over). */
        if (was >= 0 && g_catch.running)
            catch_up_line("catching up cut short (a new song's music started)");
        catchup_start(&g_catch);
        g_skip_next = 0;
        ingame_log("pacing: locked to the music started at frame %ld (%.1f ms from its frames)", started, ahead);
    }
    /* A display that shows no frame sooner than its refresh (VSync on, under 64 Hz, its ticks kept to its refresh):
     * nothing is taken off a tick, which would never reach the screen and only push the tick out of the middle of its
     * refresh; frames behind the music win it back by whole frames below. A tick held back does show, a refresh later,
     * so that step stays. */
    int fixed = fixed_display();
    if ((fixed && step > 0) || each_refresh())
        step = 0;
    g_pacer.next -= step;
    /* Catching up there: the reading as it is (catchup_frame takes the median of those since the last frame left
     * unshown), a frame left unshown only with the ticks kept to the display's refresh (the display lock running) and
     * no glass panel up (the bar, the menu, the question, a toast: their motion would stutter). Not where a song's frames
     * go out at each refresh: its chart goes by time, and has nothing to win back. */
    LONGLONG layer_cpu;
    int parts, panels;
    post_layer_cost(&layer_cpu, &parts, &panels);
    g_skip_next = catchup_frame(&g_catch, off, fixed && !each_refresh() && !panels && !layer_holds_input());
    if (g_catch.done) {
        /* Within a frame of the music again: the catch-up's line. */
        catch_up_line("caught up with the music");
        g_catch.done = 0;
    }
    /* Measuring (OPENDMT3_SOUND_WATCH): the song's first 10 s, every sixth frame, how far the frames are from the
     * lock's target (how the lock settles). */
    static int watch = -1;
    if (watch < 0) {
        char v[4];
        watch = GetEnvironmentVariableA("OPENDMT3_SOUND_WATCH", v, sizeof v) > 0;
    }
    long frame = ingame_frame() + 1 - started;
    if (watch > 0 && frame <= 600 && frame % 6 == 0)
        ingame_log("pacing: song frame %ld, the music %.1f ms ahead of the frames, %.1f ms from the lock's target",
                   frame, ahead - g_song.base, off);
}

/* At most one frame queued: the previous frame's present done on the GPU before this one is handed over. */
static void wait_previous_frame(IDirect3DDevice9 *dev)
{
    if (!g_queue_checked) {
        char v[8];
        g_queue_checked = 1;
        g_queue_deep = GetEnvironmentVariableA("OPENDMT3_QUEUE", v, sizeof v) > 0 && !lstrcmpiA(v, "deep");
        ingame_log("picture: %s", g_queue_deep ? "frames queued as Direct3D allows (measuring)" : "at most one frame queued");
    }
    if (g_queue_deep || !g_frame_done || !g_frame_done_issued)
        return;
    LARGE_INTEGER start, now;
    QueryPerformanceCounter(&start);
    for (;;) {
        HRESULT hr = IDirect3DQuery9_GetData(g_frame_done, NULL, 0, D3DGETDATA_FLUSH);
        /* Done, or the device lost (it answers nothing until the game resets it). */
        if (hr != S_FALSE)
            break;
        QueryPerformanceCounter(&now);
        /* A tenth of a second at most: a frame that slow is a stall, not a queue. */
        if (now.QuadPart - start.QuadPart > g_frequency.QuadPart / 10)
            break;
        /* Asked again after a sleep, not a spin, so the core is free for the driver's threads and the game's own: a
         * millisecond (the game set Windows' timer to 1 ms at its start) while the frame's tick is more than 2 ms off
         * either way or the pacer keeps none; within 2 ms of it, only the rest of this thread's turn given away, so a
         * frame the GPU finishes then still leaves on its tick (the pacer's own wait takes the last 2 ms to it). */
        LONGLONG off = g_pacer.next - now.QuadPart, close_by = g_frequency.QuadPart / 500;
        if (!g_pacer.next || off > close_by || off < -close_by)
            Sleep(1);
        else
            SwitchToThread();
    }
    g_frame_done_issued = 0;
}

/* After the present: the event the next frame waits for. */
static void mark_frame_done(IDirect3DDevice9 *dev)
{
    if (g_queue_deep)
        return;
    if (!g_frame_done && FAILED(IDirect3DDevice9_CreateQuery(dev, D3DQUERYTYPE_EVENT, &g_frame_done)))
        g_frame_done = NULL;
    if (g_frame_done && SUCCEEDED(IDirect3DQuery9_Issue(g_frame_done, D3DISSUE_END)))
        g_frame_done_issued = 1;
}

/* The process's room (OPENDMT3_MEMORY_WATCH, measuring only, never set by the launcher): every ten seconds the 32-bit
 * process's address space walked region by region from a thread of its own (a walk of its four gigabytes takes
 * milliseconds no frame of the game waits for), and at the next frame after ten seconds the device's texture memory
 * left as Direct3D counts it (a call on the device, so made on the game's own thread, in the present). */
static int g_memory_watch;
static LONGLONG g_memory_device_at;

static DWORD WINAPI memory_watch(LPVOID unused)
{
    (void)unused;
    /* The space a program's own addresses can take (to 4 GB for the large-address-aware client on a 64-bit system). */
    SYSTEM_INFO si;
    GetSystemInfo(&si);
    for (;;) {
        MemoryTally t;
        memset(&t, 0, sizeof t);
        uintptr_t at = (uintptr_t)si.lpMinimumApplicationAddress, end = (uintptr_t)si.lpMaximumApplicationAddress;
        MEMORY_BASIC_INFORMATION m;
        while (at < end && VirtualQuery((const void *)at, &m, sizeof m) == sizeof m) {
            memory_tally_add(&t, m.RegionSize, m.State == MEM_FREE      ? MEMORY_FREE
                                               : m.State == MEM_RESERVE ? MEMORY_RESERVED
                                                                        : MEMORY_COMMITTED);
            /* The next region starts where this one ends; one that ends at the top of the space wraps to 0. */
            uintptr_t next = (uintptr_t)m.BaseAddress + m.RegionSize;
            if (next <= at)
                break;
            at = next;
        }
        /* Windows' own count of the same, beside the walk's. */
        MEMORYSTATUSEX ms;
        ms.dwLength = sizeof ms;
        int have = GlobalMemoryStatusEx(&ms);
        ingame_log("memory: address space %lu MB free (the largest free block %lu MB), %lu MB reserved, %lu MB "
                   "committed, in %lu regions; Windows' count %lu MB free of %lu MB", (unsigned long)(t.free >> 20),
                   (unsigned long)(t.largest_free >> 20), (unsigned long)(t.reserved >> 20),
                   (unsigned long)(t.committed >> 20), t.regions,
                   have ? (unsigned long)(ms.ullAvailVirtual >> 20) : 0UL,
                   have ? (unsigned long)(ms.ullTotalVirtual >> 20) : 0UL);
        Sleep(10000);
    }
    return 0;
}

/* The device's texture memory left, every ten seconds while the room is watched (from the present: `now` its count). */
static void memory_watch_device(IDirect3DDevice9 *dev, LONGLONG now)
{
    if (!g_memory_watch || now - g_memory_device_at < 10 * g_frequency.QuadPart)
        return;
    g_memory_device_at = now;
    ingame_log("memory: the device's texture memory %u MB available, as Direct3D counts it",
               IDirect3DDevice9_GetAvailableTextureMem(dev) >> 20);
}

/* Input latency (OPENDMT3_LATENCY_WATCH, measuring only): a press's time, the frame the game first saw it in (and
 * when its read saw it), and that frame's present done on the GPU. */
static int g_latency_watch = -1;
static LONGLONG g_press_at, g_press_read;
static long g_press_frame = -1;
static double g_latency_sum, g_latency_max;
static LONG g_latency_count;
static IDirect3DQuery9 *g_latency_done;

void ingame_press(void)
{
    if (g_latency_watch < 0) {
        char v[8];
        g_latency_watch = GetEnvironmentVariableA("OPENDMT3_LATENCY_WATCH", v, sizeof v) > 0;
    }
    if (!g_latency_watch)
        return;
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    /* The message's own time (GetMessageTime, ms) is earlier than now by the wait in the queue: counted too. */
    LONG queued = (LONG)(GetTickCount() - (DWORD)GetMessageTime());
    g_press_at = now.QuadPart - (queued > 0 && queued < 1000 ? (LONGLONG)queued * g_frequency.QuadPart / 1000 : 0);
    g_press_frame = -1;
}

/* The game read the mouse's button down: this frame carries the press (the first after it), read now. */
static void press_seen(const BYTE *keys)
{
    if (g_latency_watch > 0 && g_press_at && g_press_frame < 0 && (keys[VK_LBUTTON] & 0x80)) {
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        g_press_frame = ingame_frame() + 1;
        /* The read's own time: the press to it is the wait for the game's next read, it to the present the frame's. */
        g_press_read = now.QuadPart;
    }
}

/* After the present (made at `presented`) of the frame that carries the press: wait for it on the GPU, then the
 * press's latency, and its parts: to the game's read of it, from there to the present, from there to done. */
static void press_done(IDirect3DDevice9 *dev, LONGLONG presented)
{
    if (g_latency_watch <= 0 || g_press_frame < 0 || g_press_frame != ingame_frame())
        return;
    if (!g_latency_done && FAILED(IDirect3DDevice9_CreateQuery(dev, D3DQUERYTYPE_EVENT, &g_latency_done)))
        g_latency_done = NULL;
    if (g_latency_done && SUCCEEDED(IDirect3DQuery9_Issue(g_latency_done, D3DISSUE_END))) {
        LARGE_INTEGER start, now;
        QueryPerformanceCounter(&start);
        do {
            QueryPerformanceCounter(&now);
        } while (IDirect3DQuery9_GetData(g_latency_done, NULL, 0, D3DGETDATA_FLUSH) == S_FALSE &&
                 now.QuadPart - start.QuadPart < g_frequency.QuadPart / 2);
        double f = (double)g_frequency.QuadPart, ms = (double)(now.QuadPart - g_press_at) * 1000.0 / f;
        g_latency_sum += ms;
        g_latency_count++;
        if (ms > g_latency_max)
            g_latency_max = ms;
        ingame_log("latency: press to its frame done %.2f ms (to the game's read %.2f, read to present %.2f, present "
                   "to done %.2f; frame %ld; %s, %s; mean %.2f over %ld, longest %.2f)", ms,
                   (double)(g_press_read - g_press_at) * 1000.0 / f, (double)(presented - g_press_read) * 1000.0 / f,
                   (double)(now.QuadPart - presented) * 1000.0 / f, g_press_frame,
                   g_queue_deep ? "queue as Direct3D allows" : "one frame queued",
                   g_started_late ? "started just in time" : "started at once", g_latency_sum / g_latency_count,
                   (long)g_latency_count, g_latency_max);
    }
    g_press_at = 0;
    g_press_frame = -1;
}

/* Measuring (OPENDMT3_PRESS_MARK=on, never set by the launcher): a white square at the picture's bottom left in every
 * frame whose read of the keys sees the mouse's button down, a photodiode's target, so the time from a click to light
 * there is the game's own way from its input to the screen (the frame that carries a press is the one the latency watch
 * times). Whether it is on (-1: not read yet), and whether this frame's read saw the button down. */
static int g_press_mark = -1, g_mark_down;

/* The press mark into the chain's picture, before the frame's present (nothing with no chain, or the button up). */
static void press_mark(IDirect3DDevice9 *dev)
{
    if (g_press_mark < 0) {
        /* Read once; a value too long for the buffer (GetEnvironmentVariableA then writes nothing) is not "on". */
        char v[4] = "";
        DWORD got = GetEnvironmentVariableA("OPENDMT3_PRESS_MARK", v, sizeof v);
        g_press_mark = got > 0 && got < sizeof v && !lstrcmpiA(v, "on");
        if (g_press_mark)
            ingame_log("latency: the press mark on (a white square at the picture's bottom left while the button is "
                       "down)");
    }
    int w, h;
    if (g_press_mark <= 0 || !g_mark_down || !post_back_buffer(&w, &h) || w <= 0 || h <= 0)
        return;
    /* A tenth of the picture's height a side (at least 32 pixels), in its bottom left corner. */
    int x, y, pw, ph;
    post_picture(&x, &y, &pw, &ph);
    int side = ph / 10 > 32 ? ph / 10 : 32;
    D3DRECT r = {x, y + ph - side, x + side, y + ph};
    /* Into the real back buffer, the game's viewport, scissor rectangle and scissor test kept round it (setting a
     * render target sets the viewport and the scissor rectangle to the whole target). */
    D3DVIEWPORT9 vp;
    RECT clip;
    DWORD scissor = FALSE;
    IDirect3DDevice9_GetViewport(dev, &vp);
    HRESULT had_clip = IDirect3DDevice9_GetScissorRect(dev, &clip);
    IDirect3DDevice9_GetRenderState(dev, D3DRS_SCISSORTESTENABLE, &scissor);
    post_target(dev, 1);
    IDirect3DDevice9_SetRenderState(dev, D3DRS_SCISSORTESTENABLE, FALSE);
    IDirect3DDevice9_Clear(dev, 1, &r, D3DCLEAR_TARGET, 0xFFFFFFFF, 1.0f, 0);
    IDirect3DDevice9_SetRenderState(dev, D3DRS_SCISSORTESTENABLE, scissor);
    /* The game's target back, then its viewport and scissor rectangle over what that set. */
    post_target(dev, 0);
    IDirect3DDevice9_SetViewport(dev, &vp);
    if (SUCCEEDED(had_clip))
        IDirect3DDevice9_SetScissorRect(dev, &clip);
}

/* Wait `ticks` of the counter: sleep while more than 2 ms is left, then spin to the tick (Sleep alone is too
 * coarse for an even frame). */
static void wait_ticks(LONGLONG ticks)
{
    LARGE_INTEGER start, now;
    QueryPerformanceCounter(&start);
    LONGLONG until = start.QuadPart + ticks;
    for (;;) {
        QueryPerformanceCounter(&now);
        LONGLONG left = until - now.QuadPart;
        if (left <= 0)
            return;
        LONGLONG ms = left * 1000 / g_frequency.QuadPart;
        if (ms > 2)
            Sleep((DWORD)(ms - 2));
        else
            YieldProcessor();
    }
}

/* ------------------------------------------------------------------------------------- frames just in time */

/* Whether frames are started just in time: even pacing's clock runs, OPENDMT3_JIT=off (measuring only) is not set, nor
 * the deep queue (measuring Direct3D's own queue, which waiting for each frame's picture would take away). */
static int jit_wanted(void)
{
    if (g_jit_off < 0) {
        /* Read once; a value too long for the buffer (GetEnvironmentVariableA then writes nothing) is not "off". */
        char v[8] = "";
        DWORD got = GetEnvironmentVariableA("OPENDMT3_JIT", v, sizeof v);
        /* The deep queue is known by now: the frame's present asks wait_previous_frame first. */
        g_jit_off = (got > 0 && got < sizeof v && !lstrcmpiA(v, "off")) || g_queue_deep;
        ingame_log("pacing: %s", g_jit_off ? "every frame started at once (measuring)"
                                           : "each frame started just in time for its tick, by openDMT3's clock");
    }
    return !g_jit_off && g_own_clock && g_pacer.period > 0;
}

/* This frame's picture done on the GPU, waited for until its tick at most (an event query issued after its last draw,
 * the commands flushed): when it was done on the counter, 0 when it was not by the tick, -1 when it cannot be known
 * (no query, a lost device, no tick yet). */
static LONGLONG wait_ready(IDirect3DDevice9 *dev)
{
    if (!g_pacer.next)
        return -1;
    if (!g_ready && FAILED(IDirect3DDevice9_CreateQuery(dev, D3DQUERYTYPE_EVENT, &g_ready)))
        g_ready = NULL;
    if (!g_ready || FAILED(IDirect3DQuery9_Issue(g_ready, D3DISSUE_END)))
        return -1;
    LARGE_INTEGER now;
    for (;;) {
        /* Asked with the commands flushed, as wait_previous_frame asks: a frame's draws not yet handed to the driver
         * would never answer. */
        HRESULT hr = IDirect3DQuery9_GetData(g_ready, NULL, 0, D3DGETDATA_FLUSH);
        QueryPerformanceCounter(&now);
        /* Done: its time. A lost device answers nothing until the game resets it: not known. */
        if (hr == S_OK)
            return now.QuadPart;
        if (hr != S_FALSE)
            return -1;
        /* Its tick came first: the frame goes as it is (the GPU finishes it after its present, as before). */
        if (now.QuadPart >= g_pacer.next)
            return 0;
        /* As wait_previous_frame asks again: a millisecond's sleep while the tick is more than 2 ms off, else only the
         * rest of this thread's turn (the GPU's work is what is waited for: no spin over the driver's threads). */
        if (g_pacer.next - now.QuadPart > g_frequency.QuadPart / 500)
            Sleep(1);
        else
            SwitchToThread();
    }
}

/* Before the frame's tick (as the locks have just set it): its work on the processor since the game got control back,
 * to `drawn`, counted for the clock, then its picture waited for on the GPU until the tick at most; a frame whose
 * picture was not done by its tick is a miss. The clock counts on the processor's part: the GPU's finishing comes after
 * the frame's draws whatever starts them, and its time to an answer was found erratic where the measuring is done
 * (WSL's D3D12, other GPU work: a third of the frames answered 10 to 15 ms late where their draws took 4 ms), so a miss
 * grows the spare instead. */
static void jit_measure(IDirect3DDevice9 *dev, LONGLONG drawn)
{
    if (!jit_wanted())
        return;
    /* The processor's part ended at `drawn` (the chain's draws handed over, the frame before done): what follows is
     * the wait for the GPU to finish the picture. */
    LARGE_INTEGER cpu_done;
    cpu_done.QuadPart = drawn;
    LONGLONG done = wait_ready(dev);
    /* No start to measure from (the first frame after a reset): nothing counted. */
    if (!g_frame_start)
        return;
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    LONGLONG work = cpu_done.QuadPart - g_frame_start;
    /* In time: its picture done by its tick (or, where that cannot be known, its draws handed over before it). */
    int in_time = done > 0 || (done < 0 && cpu_done.QuadPart < g_pacer.next);
    jit_frame(&g_jit, work, in_time, g_started_late);
    if (!in_time) {
        g_jit_missed++;
        if (g_started_late)
            g_jit_missed_held++;
    }
    if (g_started_late)
        g_jit_work_sum += work;
    /* Every frame's whole: from its start to its picture done on the GPU (or to its tick, when not done by then). */
    g_jit_measured++;
    g_jit_all_sum += (done > 0 ? done : now.QuadPart) - g_frame_start;
    g_jit_cpu_sum += work;
}

/* The thread that makes the frames (the presents'): the game updates its score there. */
static DWORD g_frames_thread;
/* Whether the last frame was done before its tick, and waited for it. */
static int g_waited;

LONGLONG frame_due(int *in_time)
{
    *in_time = g_waited;
    if (!g_own_clock || g_pacer.period <= 0 || GetCurrentThreadId() != g_frames_thread)
        return 0;
    return g_pacer.next;
}

/* After the present: the game's next frame held back until just before its tick (its work, the spare, and what the
 * music lock and the display lock may still take off the tick), then the game gets control and reads its input. */
static void jit_rest(void)
{
    g_started_late = 0;
    if (!jit_wanted() || !g_pacer.next)
        return;
    /* The next frame is to be left unshown (catching up with the music): it starts at once, so the frame after it has
     * the most of the time before the refresh it takes over. */
    if (g_skip_next)
        return;
    /* A glass panel on the screen (the bar, a menu or the question, a toast): the next frame may draw its pictures
     * again (milliseconds of GDI at a frame's start), which the wait before the tick absorbs. It starts at once. */
    LONGLONG layer_cpu;
    int parts, panels;
    post_layer_cost(&layer_cpu, &parts, &panels);
    if (panels > 0)
        return;
    /* What may move the tick earlier before the next frame leaves: the music lock's step while a song's music leads
     * (none on a display that shows no frame sooner than its refresh: the lock takes nothing off a tick there), and
     * the display lock's (a 64th of a refresh). */
    double slack_ms = lock_slack_ms();
    LONGLONG slack = (LONGLONG)(slack_ms * (double)g_frequency.QuadPart / 1000.0);
    if (g_refresh_ticks)
        slack += g_refresh_ticks / 64;
    LONGLONG lead = jit_lead(&g_jit, slack);
    if (lead <= 0)
        return;
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    LONGLONG rest = g_pacer.next - lead - now.QuadPart;
    /* No room (its work and the spare fill the period, or the present itself ran late): at once. */
    if (rest <= 0)
        return;
    wait_ticks(rest);
    g_started_late = 1;
    g_jit_held++;
    g_jit_lead_sum += lead;
}

/* The post-process chain's cost over the counter's two seconds (CPU ticks summed and longest, the GPU's microseconds
 * summed over the frames that had an answer) and over the chip's half second; the passes of the last frame. */
static LONGLONG g_post_sum, g_post_max;
static double g_gpu_sum;
static LONG g_gpu_frames;
static int g_post_passes;
/* Every frame's length, one a line in milliseconds, when OPENDMT3_INGAME_FRAMES names a file (measuring only). */
static FILE *g_series;
/* Measuring only (OPENDMT3_FRAME_PARTS names a file): each frame's time by what it went on (parts_row). */
static FILE *g_parts;

/* This frame's chain cost into the counters. */
static void count_post(void)
{
    LONGLONG cpu;
    double gpu;
    post_cost(&cpu, &gpu, &g_post_passes);
    g_post_sum += cpu;
    if (cpu > g_post_max)
        g_post_max = cpu;
    if (gpu >= 0) {
        g_gpu_sum += gpu;
        g_gpu_frames++;
    }
}

/* The safety net: a frame's length with the chain's time; when the chain has made frames late, one step lighter, said
 * in the log, once on the game's screen and in a note for the launcher. */
static int g_safety = -1;
static void safety(double frame_ms)
{
    /* OPENDMT3_SAFETY=off (measuring only: a test that checks the chain's exact picture) keeps the choice as it is. */
    if (g_safety < 0) {
        char v[8];
        g_safety = !(GetEnvironmentVariableA("OPENDMT3_SAFETY", v, sizeof v) > 0 && !lstrcmpiA(v, "off"));
        if (!g_safety)
            ingame_log("post: safety net off (measuring)");
    }
    if (!g_safety || !post_running())
        return;
    LONGLONG cpu;
    double gpu;
    int passes;
    post_cost(&cpu, &gpu, &passes);
    /* The GPU's own time for the passes where the device measures it; the CPU's otherwise (the layer's left out of
     * both: post_cost gives the picture's own). */
    double chain_ms = gpu >= 0 ? gpu / 1000.0 : (double)cpu * 1000.0 / (double)g_frequency.QuadPart;
    /* Supersampled, the game's own drawing costs more too: the supersampling's share of it counts with the chain (the
     * whole frame where the card's time is not known, so a late one steps it down all the same). */
    double drawn = post_supersampling_ms();
    chain_ms += drawn >= 0 ? drawn : frame_ms;
    /* A frame with a glass panel on the screen (the bar, the menu or the question, a toast) is not judged: a panel is the
     * player's doing (or the net's own toast), never a reason to make the picture lighter. The chip alone is judged:
     * its cost is a fraction of a millisecond. */
    LONGLONG layer_cpu;
    int parts, panels;
    post_layer_cost(&layer_cpu, &parts, &panels);
    if (panels > 0)
        return;
    /* A frame shown over motion clarity's sub-frames is judged by the supersampling's part alone (logic.c
     * guard_frame_shown): their wait leaves the game's next frame one refresh, so it runs late at 180 and 240 Hz whatever
     * the chain costs. */
    /* Judged at the rate the frame ran at (a song's at the native rate, 60 elsewhere): a frame late for 240 Hz by the
     * chain's doing counts at 240, as one late for 60 does at 60. */
    if (!guard_frame_shown(&g_guard, frame_ms, chain_ms, drawn, strobe_subframes() > 1 ? strobe_subframes() : 1,
                           g_rate_due))
        return;
    int up, aa, aa_changed;
    if (post_lighten(&up, &aa, &aa_changed))
        layer_stepped_down(up, aa, aa_changed, (int)(g_rate_due + 0.5));
}

/* Frames presented since the start. */
static LONG g_presented;

long ingame_frame(void)
{
    return g_presented;
}

/* The layer's cost over the counter's two seconds: its CPU time (inside the chain's), the frames it drew in. */
static LONGLONG g_layer_cpu, g_layer_cpu_max;
static LONG g_layer_frames;
/* Frames presented while the game was held still in these two seconds (counted in the line's lengths, not as the
 * game's frames). */
static LONG g_held_frames;

/* Each kind of the layer's parts drawn in the counter's two seconds, a line each: the frames it was drawn in and its CPU
 * time a frame there (its upload and draw calls), its GPU time a frame with the diagnostic switch, its pictures drawn
 * again (each a CPU time, the longest, and the upload after); for the chip, the GDI drawings its updates needed (none
 * once its pieces are made). Then the blur's passes. */
static void layer_costs_lines(double f)
{
    static const char *const names[PART_KINDS] = {"fps chip", "bar", "bar chips", "panel", "toast", "mark", "resume"};
    LayerCosts c;
    post_layer_costs(&c);
    long redraws[PART_KINDS], gdi;
    long long ticks[PART_KINDS], longest[PART_KINDS];
    layer_redraws(redraws, ticks, longest, &gdi);
    for (int k = 0; k < PART_KINDS; k++) {
        if (!c.frames[k] && !redraws[k])
            continue;
        char gpu[160] = "GPU not measured", again[160] = "";
        if (c.timing == 1 && c.gpu_n[k])
            snprintf(gpu, sizeof gpu, "GPU %.1f us a frame (%ld read)", c.gpu_us[k] / c.gpu_n[k], c.gpu_n[k]);
        if (c.timing == 2 && c.gpu_n[k] && c.gpu9_n[k] && c.idle_n) {
            /* Measuring alone: one draw with the device made idle around it, nine, and the idle round with nothing.
             * The part's whole cost a frame is one draw past the idle round (its state changes and first draw); one
             * more draw past one is its drawing alone. */
            double one = c.gpu_us[k] / c.gpu_n[k], nine = c.gpu9_us[k] / c.gpu9_n[k], idle = c.idle_us / c.idle_n;
            snprintf(gpu, sizeof gpu, "GPU %.1f us a frame (its drawing %.1f; one draw alone %.1f us, nine %.1f, the idle "
                     "round %.1f; %ld and %ld frames)", one - idle, (nine - one) / 8.0, one, nine, idle, c.gpu_n[k],
                     c.gpu9_n[k]);
        }
        if (redraws[k])
            snprintf(again, sizeof again, ", drawn again %ld times at %.1f us (longest %.1f), uploaded %ld times at %.1f us",
                     redraws[k], (double)ticks[k] * 1e6 / f / redraws[k], (double)longest[k] * 1e6 / f, c.uploads[k],
                     c.uploads[k] ? (double)c.upload_ticks[k] * 1e6 / f / c.uploads[k] : 0.0);
        char tail[48] = "";
        if (k == PART_FPS)
            snprintf(tail, sizeof tail, ", %ld GDI drawings in its updates", gdi);
        ingame_log("layer cost %s: %ld frames, CPU %.1f us a frame, %s%s%s", names[k], c.frames[k],
                   c.frames[k] ? (double)c.cpu[k] * 1e6 / f / c.frames[k] : 0.0, gpu, again, tail);
    }
    if (c.composed)
        ingame_log("layer cost compose: %ld parts composed into their own textures", c.composed);
    if (c.blur_passes || c.blur_gpu_n) {
        char gpu[160] = "GPU not measured";
        if (c.timing == 1 && c.blur_gpu_n)
            snprintf(gpu, sizeof gpu, "GPU %.1f us a frame with passes (%ld read)", c.blur_gpu_us / c.blur_gpu_n,
                     c.blur_gpu_n);
        if (c.timing == 2 && c.blur_gpu_n && c.blur_gpu9_n && c.idle_n) {
            /* Measuring alone: a frame's pass(es) once, nine times over, and the idle round with nothing: their whole
             * cost a frame is once past the idle round (its own target's switch included); one more is their work. */
            double one = c.blur_gpu_us / c.blur_gpu_n, nine = c.blur_gpu9_us / c.blur_gpu9_n, idle = c.idle_us / c.idle_n;
            snprintf(gpu, sizeof gpu, "GPU %.1f us a frame with passes (their work %.1f; once alone %.1f us, nine times "
                     "%.1f, the idle round %.1f; %ld and %ld frames)", one - idle, (nine - one) / 8.0, one, nine, idle,
                     c.blur_gpu_n, c.blur_gpu9_n);
        }
        ingame_log("layer cost blur: %ld passes, %s", c.blur_passes, gpu);
    }
    if (c.timing == 3 && c.frame_n)
        ingame_log("layer cost frame: the chain and the layer %.1f us a frame, the device idle before and after (%ld "
                   "frames)", c.frame_us / c.frame_n, c.frame_n);
}

/* The smooth line's words for the two-second frames line (below). */
static const char *smooth_shown_line(LONGLONG span, double f);
/* The smooth line's sub-frames shown since the chip's last numbers (half a second). */
static long g_chip_subs;

/* The counter's line every two seconds, and the chip's numbers twice a second. `game`: a frame of the game's (0: one
 * of ours while it is held still, which advances none of its timers, its music or its frame number). */
static void count_present(LONGLONG now, int game)
{
    if (game) {
        g_presented++;
        sound_frame();
    } else {
        g_held_frames++;
    }
    g_frames++;
    g_chip_frames++;
    count_post();
    LONGLONG layer_cpu;
    int parts, panels;
    post_layer_cost(&layer_cpu, &parts, &panels);
    if (parts > 0) {
        g_layer_frames++;
        g_layer_cpu += layer_cpu;
        if (layer_cpu > g_layer_cpu_max)
            g_layer_cpu_max = layer_cpu;
    }
    if (g_last_frame) {
        LONGLONG gap = now - g_last_frame;
        /* One more length counted in this window. */
        g_gaps++;
        g_gap_sum += gap;
        g_gap_squares += (double)gap * (double)gap;
        if (gap > g_gap_max)
            g_gap_max = gap;
        LONGLONG quarter = gap * 4000 / g_frequency.QuadPart;
        g_buckets[quarter < BUCKETS ? quarter : BUCKETS - 1]++;
        /* The series and the safety net follow the game's frames only. */
        if (g_series && game)
            fprintf(g_series, "%.4f\n", (double)gap * 1000.0 / (double)g_frequency.QuadPart);
        /* The frame after one left unshown is not judged: it may go out late in its refresh, two frames' work done for
         * it in one, the catch-up's doing, never the chain's. */
        if (game && !g_after_skip)
            safety((double)gap * 1000.0 / (double)g_frequency.QuadPart);
    }
    g_last_frame = now;
    if (!g_count_from)
        g_count_from = g_chip_from = now;
    double f = (double)g_frequency.QuadPart;
    if (now - g_chip_from >= g_frequency.QuadPart / 2) {
        /* The chip: frames a second over the last half second (it shows them and the frame's mean length; the chain's
         * own time is in the log's lines, never on the screen). */
        double fps = g_chip_frames * f / (double)(now - g_chip_from);
        /* The numbers to the layer, which draws the chip's picture again at the next frame inside the chain, from its
         * kept pieces (no GDI work): with the smooth line's sub-frames shown, the pictures shown a second too. */
        layer_fps(fps, g_chip_subs > 0 ? (g_chip_frames + g_chip_subs) * f / (double)(now - g_chip_from) : 0.0);
        g_chip_frames = 0;
        g_chip_subs = 0;
        g_chip_from = now;
    }
    LONGLONG span = now - g_count_from;
    if (span < 2 * g_frequency.QuadPart)
        return;
    /* Every frame's length since the last line; at least one, so the very first window divides by something. */
    int gaps = g_gaps > 0 ? (int)g_gaps : 1;
    double mean = (double)g_gap_sum / gaps, var = g_gap_squares / gaps - mean * mean;
    /* The slowest 1 %: the length that 99 % of the frames stay within; and the frames over 20 ms. */
    LONG seen = 0, over = 0, need = (LONG)(gaps * 0.99);
    double p99 = 0;
    for (int i = 0; i < BUCKETS; i++) {
        if (seen < need && seen + g_buckets[i] >= need)
            p99 = (i + 1) / 4.0;
        seen += g_buckets[i];
        if (i >= 80)
            over += g_buckets[i];
    }
    ingame_log("frames: %.1f a second, frame time %.2f ms (sd %.2f, 99 %% within %.2f, longest %.2f, over 20 ms %.1f %%); "
               "openDMT3 %.1f us a frame (longest %.1f)%s", (double)g_frames * f / (double)span, mean * 1000 / f,
               (var > 0 ? sqrt(var) : 0) * 1000 / f, p99, (double)g_gap_max * 1000 / f, 100.0 * over / gaps,
               (double)g_layer_sum * 1e6 / f / g_frames, (double)g_layer_max * 1e6 / f, smooth_shown_line(span, f));
    if (jit_wanted()) {
        /* The frames started just in time in these two seconds (the game's own: held frames are not), how far ahead of
         * their tick, their work then; the clock's view now; the frames whose picture was not done by their tick. */
        double held = g_jit_held > 0 ? (double)g_jit_held : 1.0, measured = g_jit_measured > 0 ? g_jit_measured : 1.0;
        ingame_log("jit: %ld of %ld frames started just in time, %.2f ms before their tick (their work %.2f ms; the "
                   "clock counts on %.2f with %.2f spare); %ld not done by their tick (%ld of those started just in "
                   "time); every frame's work %.2f ms to its picture done, %.2f of it on the processor",
                   (long)g_jit_held,
                   (long)(g_frames - g_held_frames), (double)g_jit_lead_sum * 1000.0 / f / held,
                   (double)g_jit_work_sum * 1000.0 / f / held, (double)jit_work(&g_jit) * 1000.0 / f,
                   (double)g_jit.spare * 1000.0 / f, (long)g_jit_missed, (long)g_jit_missed_held,
                   (double)g_jit_all_sum * 1000.0 / f / measured, (double)g_jit_cpu_sum * 1000.0 / f / measured);
        g_jit_held = g_jit_missed = g_jit_missed_held = g_jit_measured = 0;
        g_jit_lead_sum = g_jit_work_sum = g_jit_all_sum = g_jit_cpu_sum = 0;
    }
    /* The background videos in these two seconds. */
    video_summary(f);
    /* The flip model: what the presents were shown at (the refreshes the display's mode gives a frame, its rate rounded
     * to the nearest 60th). A display found to follow the frames (a variable refresh rate) has no refresh to keep the
     * ticks in: the display lock stops until it is found keeping its own refresh again. Only frames shown whole are
     * judged (flip.c, logic.c display_follows): while motion clarity's sub-frames run, a present every refresh drives a
     * display that follows the frames at its own rate just as a fixed one is driven, so the two cannot be told apart
     * and the sub-frames, timed by openDMT3's clock either way, go on the same on both. */
    flip_summary((g_refresh_hz + 30) / 60);
    /* The game's screen's rate, followed (a window moved, a mode changed with no reset). */
    follow_display();
    if (flip_follows_frames() && !g_vrr_kept && g_refresh_ticks) {
        g_vrr_kept = g_refresh_ticks;
        g_refresh_ticks = 0;
    } else if (!flip_follows_frames() && g_vrr_kept) {
        /* Back to a fixed refresh: the display lock at the rate the display's mode gave. */
        g_refresh_ticks = g_vrr_kept;
        g_vrr_kept = 0;
    }
    if (g_subs) {
        /* Motion clarity's sub-frames past each frame's first, and those that left more than half a refresh late. */
        ingame_log("strobe: %ld sub-frames after the frames' own, %ld of them over half a refresh late", (long)g_subs,
                   (long)g_subs_late);
        g_subs = g_subs_late = 0;
    }
    if (post_running())
        ingame_log("post: %d passes a frame, CPU %.1f us a frame (longest %.1f), GPU %s", g_post_passes,
                   (double)g_post_sum * 1e6 / f / g_frames, (double)g_post_max * 1e6 / f,
                   g_gpu_frames ? "measured" : "not measured here");
    if (g_refresh_ticks && g_phase_max >= 0) {
        ingame_log("display: ticks at %.2f to %.2f of a refresh (%d Hz)", g_phase_min, g_phase_max, g_refresh_hz);
        /* A display whose raster never moves (a driver that answers the same line every time) gives no phase: the
         * lock would only push the ticks one way, so it stops. */
        if (g_phase_max - g_phase_min <= 0.0) {
            g_refresh_ticks = 0;
            ingame_log("display: the raster position does not move: ticks not kept to the display");
            /* Nor sub-frames: ticks no longer kept mid-refresh drift against it, and a sub-frame would now and then
             * miss its refresh or share one (a flash with black frames). */
            strobe_refresh(0, g_vsync);
        }
    }
    g_phase_min = 2;
    g_phase_max = -1;
    if (post_running() && g_gpu_frames)
        ingame_log("post: GPU %.1f us a frame over %ld frames", g_gpu_sum / g_gpu_frames, (long)g_gpu_frames);
    /* The layer: in how many frames it drew, its CPU time in them, and the frames presented while the game was held
     * still; then each kind of part's cost (layer_costs_line). */
    ingame_log("layer: drew in %ld of %ld frames, CPU %.1f us a frame drawn (longest %.1f)%s", (long)g_layer_frames,
               (long)g_frames, g_layer_frames ? (double)g_layer_cpu * 1e6 / f / g_layer_frames : 0.0,
               (double)g_layer_cpu_max * 1e6 / f, g_held_frames ? ", the game held still" : "");
    layer_costs_lines(f);
    /* The picture's GPU time by pass, when measured (OPENDMT3_PASS_TIMES=on). */
    post_pass_times_line();
    g_layer_cpu = g_layer_cpu_max = 0;
    g_layer_frames = 0;
    g_held_frames = 0;
    sound_summary();
    native_summary();
    g_post_sum = g_post_max = 0;
    g_gpu_sum = 0;
    g_gpu_frames = 0;
    if (g_series)
        fflush(g_series);
    if (g_parts)
        fflush(g_parts);
    memset(g_buckets, 0, sizeof g_buckets);
    g_frames = 0;
    g_gap_sum = g_gap_max = g_layer_sum = g_layer_max = 0;
    g_gap_squares = 0;
    g_gaps = 0;
    /* g_last_frame is kept: the next frame's length runs from this one, the log's writing in it. */
    g_count_from = now;
}

/* The time openDMT3's own code took in this frame (the hooks add theirs as they run). */
static LONGLONG g_layer_frame;

void ingame_cost(LONGLONG ticks)
{
    g_layer_frame += ticks;
}

/* A present of the device: flipped (flip.c), the whole back buffer, which is the client's size, with no rectangle,
 * window or region (Direct3D refuses them for FLIPEX); copied, as given. Then, flipped and for a frame's own present
 * (`own`; not one of motion clarity's sub-frames), its statistics read: one reading a frame, so the presents counted
 * between two readings are the frame's own and its sub-frames. */
static HRESULT present_now(IDirect3DDevice9 *dev, const RECT *src, const RECT *dst, HWND window, const RGNDATA *dirty,
                           int own)
{
    if (!flip_device(dev))
        return real_present(dev, src, dst, window, dirty);
    HRESULT hr = real_present(dev, NULL, NULL, NULL, NULL);
    if (own)
        flip_after_present();
    return hr;
}

/* Motion clarity: sub-frames 1 to n - 1 of the frame presented at `presented`, each drawn at once (the back buffer's
 * copy for the present before it is the GPU's next work, so the draw never reaches it) and presented a refresh after
 * the one before. */
static void present_subframes(IDirect3DDevice9 *dev, LONGLONG presented, int n, const RECT *src, const RECT *dst,
                              HWND window, const RGNDATA *dirty)
{
    /* Measuring (strobe.c's watched frames): when each present went, from the frame's first, into one line. */
    char when[160] = "0.00";
    int at = 4;
    for (int k = 1; k < n; k++) {
        /* Drawn first, so the wait below covers its GPU work. */
        strobe_draw(dev, k);
        LARGE_INTEGER t;
        QueryPerformanceCounter(&t);
        /* Its refresh: k refreshes after the frame's own present. */
        LONGLONG due = presented + (LONGLONG)k * g_sub_ticks;
        if (due > t.QuadPart)
            wait_ticks(due - t.QuadPart);
        else if (t.QuadPart - due > g_sub_ticks / 2)
            g_subs_late++;
        /* Counted for the two-second line, late or not. */
        g_subs++;
        QueryPerformanceCounter(&t);
        /* Not the frame's own present: the flip model's statistics are read once a frame, at its own. */
        HRESULT hr = present_now(dev, src, dst, window, dirty, 0);
        /* Its time from the frame's first, into the watched line while it has room. */
        if (at < (int)sizeof when - 12)
            at += snprintf(when + at, sizeof when - (size_t)at, ", %.2f",
                           (double)(t.QuadPart - presented) * 1000.0 / (double)g_frequency.QuadPart);
        /* A present that failed (a lost device): the rest wait for the game's reset. */
        if (FAILED(hr))
            break;
    }
    if (strobe_watched())
        ingame_log("strobe: frame %ld's %d presents at %s ms from its first", ingame_frame(), n, when);
}

/* The smooth line's self-check (measuring: OPENDMT3_SMOOTH_CHECK=N, every Nth frame the smooth line could draw
 * again): whether this frame is one, and its unmoved redraw set beside its own picture, the most a channel differs
 * said in the log (0 or 1 of 255 is the same picture: the redraw is the game's frame call for call). */
static int g_check_every = -1;
static long g_check_frames, g_check_worst = -1;

static int smooth_check_due(void)
{
    if (g_check_every < 0) {
        char v[16] = "";
        DWORD got = GetEnvironmentVariableA("OPENDMT3_SMOOTH_CHECK", v, sizeof v);
        g_check_every = got > 0 && got < sizeof v ? atoi(v) : 0;
        if (g_check_every < 0)
            g_check_every = 0;
    }
    return g_check_every > 0 && smooth_ready() && ++g_check_frames % g_check_every == 0;
}

static void smooth_check(IDirect3DDevice9 *dev)
{
    long at = -1;
    int w = 0, h = 0, most = -1;
    if (smooth_redraw(dev, 0.0) && post_present_again(dev) && post_check_take(dev, 1))
        most = post_check_compare(&at, &w, &h);
    if (most > g_check_worst)
        g_check_worst = most;
    ingame_log("smooth line: self-check at frame %ld: the frame drawn again unmoved differs from its own by %d of 255 "
               "at most%s (at %ldx%ld of %dx%d; the worst so far %ld)", ingame_frame(), most,
               most < 0 ? " (nothing compared)" : "", at >= 0 && w ? at % w : -1L, at >= 0 && w ? at / w : -1L, w, h,
               g_check_worst);
}

/* The smooth line's sub-frames shown since the last two-second line, and its words there: the pictures shown a second,
 * the game's own frames and the sub-frames (empty with no smooth line). */
static long g_smooth_shown;

static const char *smooth_shown_line(LONGLONG span, double f)
{
    static char line[96];
    line[0] = 0;
    if (smooth_on() && span > 0)
        snprintf(line, sizeof line, "; pictures shown %.1f a second (%.1f of them sub-frames)",
                 (double)(g_frames + g_smooth_shown) * f / (double)span, (double)g_smooth_shown * f / (double)span);
    g_smooth_shown = 0;
    return line;
}

/* When the game's next frame starts, as jit_rest holds it: the pacer's next tick less the lead it keeps (the music
 * lock's and the display lock's slack as jit_rest counts them); 0 when it starts at once (no frames started just in
 * time, or no room before the tick). */
static LONGLONG next_frame_start(void)
{
    if (!jit_wanted() || !g_pacer.next || g_skip_next)
        return 0;
    double slack_ms = lock_slack_ms();
    LONGLONG slack = (LONGLONG)(slack_ms * (double)g_frequency.QuadPart / 1000.0);
    if (g_refresh_ticks)
        slack += g_refresh_ticks / 64;
    LONGLONG lead = jit_lead(&g_jit, slack);
    return lead > 0 ? g_pacer.next - lead : 0;
}

/* The smooth line's sub-frames of the frame just presented at `presented`: at each next refresh, while one ends before
 * the game's next frame starts (by a sub-frame's time of late: the longest of the recent ones, a slow one aging out
 * over a second or two, so a frame with no room tries again later), the frame drawn again with the line where it is at
 * that refresh, through the chain, presented. None with a glass panel up (the frame's own blur stands), while the game
 * is to be held, when frames are not started just in time, or when the frame was not recorded whole. The game's own
 * frame never waits for one. */
/* Measuring (OPENDMT3_SMOOTH_STRIP=DIR): from the 400th frame the smooth line draws again with the line in it, and
 * the first after it whose frame before had sub-frames, six frames' pictures in a row, the game's own and each
 * sub-frame's for every refresh before the game's next frame, written into DIR as BMPs (strip-FRAME-K.bmp) once the
 * six are done. Each picture is copied on the card as it is drawn, and the sub-frames are drawn for their refreshes
 * but neither waited for nor presented, so the game's frames keep their pace through the strip (written as they came,
 * or presented where there was no room, they made the game's frames 74 ms apart and the strip a jump at each). */
static int g_strip_left = -1, g_strip_wait = 400, g_strip_now, g_strip_started, g_prev_shown;
static char g_strip_dir[MAX_PATH];

/* The frame a strip picture belongs to: its own picture's number (its sub-frames come after the count moved on). */
static long g_strip_frame;

/* The strip's pictures until they are written: each a copy on the card, its frame and its K (six frames of at most
 * five refreshes each at 300 Hz fit). */
#define STRIP_MOST 32
static IDirect3DSurface9 *g_strip_copy[STRIP_MOST];
static long g_strip_at[STRIP_MOST];
static int g_strip_k[STRIP_MOST], g_strip_n;

static void strip_picture(IDirect3DDevice9 *dev, int k)
{
    if (k == 0)
        g_strip_frame = ingame_frame();
    /* More than the strip has room for: left out (said with the count when written). */
    if (g_strip_n >= STRIP_MOST)
        return;
    IDirect3DSurface9 *copy = post_copy_shown(dev);
    if (!copy)
        return;
    g_strip_copy[g_strip_n] = copy;
    g_strip_at[g_strip_n] = g_strip_frame;
    g_strip_k[g_strip_n] = k;
    g_strip_n++;
}

/* The strip's copies let go (written, or before a reset: a default-pool object alive fails it). */
static void strip_drop(void)
{
    for (int i = 0; i < g_strip_n; i++) {
        IDirect3DSurface9_Release(g_strip_copy[i]);
        g_strip_copy[i] = NULL;
    }
    g_strip_n = 0;
}

/* The strip's pictures written, once its six frames are done: the frame this runs in is late, the strip is over. */
static void strip_write(IDirect3DDevice9 *dev)
{
    int written = 0;
    for (int i = 0; i < g_strip_n; i++) {
        char path[MAX_PATH * 2];
        snprintf(path, sizeof path, "%s\\strip-%06ld-%d.bmp", g_strip_dir, g_strip_at[i], g_strip_k[i]);
        written += post_write_copy(dev, g_strip_copy[i], path);
    }
    ingame_log("smooth: the strip's %d pictures written into %s (%d copied)", written, g_strip_dir, g_strip_n);
    strip_drop();
}

/* Whether this frame's pictures go into the strip (asked once a frame, after the chain ran); the strip written once
 * its frames are done. */
static int strip_frame(IDirect3DDevice9 *dev)
{
    if (!g_strip_left && g_strip_n)
        strip_write(dev);
    if (g_strip_left < 0) {
        DWORD got = GetEnvironmentVariableA("OPENDMT3_SMOOTH_STRIP", g_strip_dir, sizeof g_strip_dir);
        g_strip_left = got > 0 && got < sizeof g_strip_dir ? 6 : 0;
        /* Its folder, made when it is not there. */
        if (g_strip_left)
            CreateDirectoryA(g_strip_dir, NULL);
    }
    if (!g_strip_left || !smooth_ready() || replay_counts().line_draws <= 0)
        return 0;
    if (g_strip_wait > 0) {
        g_strip_wait--;
        return 0;
    }
    /* Started where the frame before had sub-frames, then frame after frame. */
    if (!g_strip_started && !g_prev_shown)
        return 0;
    g_strip_started = 1;
    g_strip_left--;
    return 1;
}

static void smooth_subframes(IDirect3DDevice9 *dev, LONGLONG presented, const RECT *dst, HWND window,
                             const RGNDATA *dirty)
{
    static LONGLONG longest;
    LONGLONG layer_cpu;
    int parts, panels;
    post_layer_cost(&layer_cpu, &parts, &panels);
    LONGLONG start = next_frame_start();
    /* None where the native rate runs the songs (a reset may have turned it on since the recorder began). */
    if (!g_refresh_ticks || panels > 0 || layer_hold_wanted() || !start || !smooth_ready() || native_on())
        return;
    /* A sub-frame's time before its first is known: half a refresh. */
    if (!longest)
        longest = g_refresh_ticks / 2;
    int shown = 0, no_room = 0;
    for (int k = 1; k < 16; k++) {
        LONGLONG due = presented + (LONGLONG)k * g_refresh_ticks;
        /* Never past the game's next frame's tick, even for the strip. */
        if (g_strip_now && due >= g_pacer.next)
            break;
        LARGE_INTEGER t0;
        QueryPerformanceCounter(&t0);
        /* Room for it: drawn from now, presented at its refresh, done before the game's next frame starts, with a
         * quarter of a refresh to spare (a present that takes longer than the recent ones would make the game's frame
         * late: measured with none, 10 more frames in 4,700 were not done by their tick). */
        LONGLONG from = due > t0.QuadPart ? due : t0.QuadPart;
        /* Measuring the strip: its frames' every sub-frame, room or none (the game's frame may be late then). */
        if (!g_strip_now && from + longest + g_refresh_ticks / 4 > start) {
            no_room = due < start;
            break;
        }
        smooth_watch_stamp(k, 0);
        if (!smooth_draw(dev, due))
            break;
        const RECT *again = post_present_again(dev);
        if (!again)
            break;
        smooth_watch_stamp(k, 1);
        /* Measuring the strip: the picture for its refresh copied, the next drawn at once (no wait, no present). */
        if (g_strip_now) {
            LARGE_INTEGER copied;
            strip_picture(dev, k);
            QueryPerformanceCounter(&copied);
            smooth_watch_row(ingame_frame(), k, due, t0.QuadPart, copied.QuadPart, copied.QuadPart);
            continue;
        }
        LARGE_INTEGER t;
        QueryPerformanceCounter(&t);
        if (due > t.QuadPart)
            wait_ticks(due - t.QuadPart);
        /* Not the frame's own present: the flip model's statistics are read at its own. */
        HRESULT hr = present_now(dev, again, dst, window, dirty, 0);
        LARGE_INTEGER t1;
        QueryPerformanceCounter(&t1);
        smooth_watch_row(ingame_frame(), k, due, t0.QuadPart, t.QuadPart, t1.QuadPart);
        /* Its own time (drawing and presenting, not the wait for its refresh), the longest of the recent ones. */
        LONGLONG took = (t.QuadPart - t0.QuadPart) + (t1.QuadPart - (due > t.QuadPart ? due : t.QuadPart));
        longest = took > longest ? took : longest - (longest - took) / 16;
        shown++;
        if (FAILED(hr))
            break;
    }
    /* None drawn: the time of late ages (a thirty-second a frame, down to a sixteenth of a refresh), so one slow
     * sub-frame never keeps the rest out. */
    if (!shown) {
        longest -= longest / 32;
        if (longest < g_refresh_ticks / 16)
            longest = g_refresh_ticks / 16;
    }
    smooth_counted(shown, no_room, (double)longest * 1000.0 / (double)g_frequency.QuadPart);
    g_prev_shown = shown;
    g_smooth_shown += shown;
    g_chip_subs += shown;
}

/* Holding the game still (the menu or the question open during a song): the game's frame is kept and presented again
 * at 60 a second with the layer over it, the messages pumped here (none reaching the game's own code), its sound
 * stopped where it was; then both go on from where they stopped, the next frame a period after the music. */
static void hold_still(IDirect3DDevice9 *dev, HWND window, const RECT *dst, const RGNDATA *dirty)
{
    long frame = ingame_frame();
    LARGE_INTEGER t, from;
    QueryPerformanceCounter(&from);
    /* The score's clock (clock.c) leaves out the time the game is held: the hold's start on that clock's own time. */
    int64_t held_from = clock_now();
    sound_hold();
    layer_holding(1);
    ingame_log("hold: the game held still at frame %ld (%s)", frame,
               layer_quitting() ? "the game is ending" : "a song plays; the menu or the question is open, or the game is minimised");
    /* Our own clock for the held frames: 60 a second whatever the pacing (the client's own limiter is in the game's
     * frame, which does not run now). */
    Pacer held;
    pacer_start(&held, g_frequency.QuadPart, GAME_FPS);
    int lost = 0;
    for (;;) {
        if (!layer_pump() || !layer_hold_wanted())
            break;
        /* A lost device (another program took the display): the game must reset it, so it goes on. */
        if (IDirect3DDevice9_TestCooperativeLevel(dev) != D3D_OK) {
            lost = 1;
            break;
        }
        /* Minimised: nothing to show; the hold goes on, the thread resting. */
        if (window && IsIconic(window)) {
            Sleep(16);
            continue;
        }
        wait_previous_frame(dev);
        QueryPerformanceCounter(&t);
        LONGLONG wait = pacer_wait(&held, t.QuadPart);
        if (wait > 0)
            wait_ticks(wait);
        /* The kept frame (the game's back buffer is the chain's, untouched while the game waits) through the chain,
         * the layer over it; with motion clarity, kept and shown over its refreshes as the game's own frames are. */
        const RECT *shown = post_present(dev);
        int subs = shown && strobe_keep(dev) ? strobe_subframes() : 0;
        if (subs)
            strobe_draw(dev, 0);
        QueryPerformanceCounter(&t);
        count_present(t.QuadPart, 0);
        if (SUCCEEDED(present_now(dev, shown, dst, window, dirty, 1)) && subs > 1)
            present_subframes(dev, t.QuadPart, subs, shown, dst, window, dirty);
        mark_frame_done(dev);
        /* The sound's fade out, a step a held frame. */
        sound_hold_step();
        /* The last stage's own lines go on while held (its measures of what reaches it among them: silence). */
        mix_frame();
    }
    layer_holding(0);
    /* The hold's length taken off the score's clock from now: the game's next update counts its frame's own time, so
     * its chart goes on from where it stopped, with its music (every way out of the hold comes past here). */
    clock_held(clock_now() - held_from);
    /* Quitting: the sound only let go; otherwise played again from where it stopped. */
    sound_resume(!layer_quitting());
    QueryPerformanceCounter(&t);
    /* The game's next frame due a period after its music started again, as if the hold had not been. */
    if (g_pacer.period > 0)
        g_pacer.next = t.QuadPart + g_pacer.period;
    /* Quitting, the hold ends only for the program's own end (its quit message): nothing goes on. */
    if (layer_quitting())
        ingame_log("hold: the game let go to end at frame %ld after %.2f s held%s", ingame_frame(),
                   (double)(t.QuadPart - from.QuadPart) / (double)g_frequency.QuadPart,
                   lost ? " (the device was lost)" : "");
    else
        ingame_log("hold: the game goes on at frame %ld after %.2f s held%s", ingame_frame(),
                   (double)(t.QuadPart - from.QuadPart) / (double)g_frequency.QuadPart,
                   lost ? " (the device was lost)" : "");
}

static HRESULT STDMETHODCALLTYPE our_reset(IDirect3DDevice9 *dev, D3DPRESENT_PARAMETERS *pp);

/* Measuring only (OPENDMT3_VBLANK=wait): the present of each of the game's frames comes back at the start of the
 * display's next refresh after it was asked for, by the refreshes as the display lock reads them (refresh_phase: the
 * virtual screen's own at the exact rate), as a present with VSync on a real display does, so a display that shows no
 * frame sooner than its refresh can be measured where there is none. Before the present: when the refresh after it
 * begins (0: none waited for). */
static LONGLONG vblank_due(IDirect3DDevice9 *dev, LONGLONG now)
{
    double phase = vblank_waits() && g_vsync && g_refresh_ticks ? refresh_phase(dev) : -1.0;
    if (phase < 0)
        return 0;
    /* The rest of this refresh from now. */
    return now + (LONGLONG)((1.0 - phase) * (double)g_refresh_ticks);
}

/* Measuring only (OPENDMT3_STALL=MS[,MS...], four at most): in every song, a stall of each many milliseconds before a
 * frame's present, the n-th n times 20 s into its music, as the game's own hiccups make (a load, Windows busy). How
 * many (-1: not read yet), and each one's milliseconds. */
static int g_stalls = -1, g_stall_ms[4];

static void stall_for_measuring(void)
{
    if (g_stalls < 0) {
        char v[64] = "";
        DWORD got = GetEnvironmentVariableA("OPENDMT3_STALL", v, sizeof v);
        g_stalls = 0;
        /* Whole milliseconds, a comma between, each up to 10 s; the list stops at anything else. */
        for (char *p = got > 0 && got < sizeof v ? v : NULL; p && *p && g_stalls < 4;) {
            char *end = NULL;
            long ms = strtol(p, &end, 10);
            if (end == p || ms <= 0 || ms > 10000)
                break;
            g_stall_ms[g_stalls++] = (int)ms;
            p = *end == ',' ? end + 1 : NULL;
        }
        if (g_stalls)
            ingame_log("pacing: %d stalls in each song, the first of %d ms 20 s into its music (measuring)", g_stalls,
                       g_stall_ms[0]);
    }
    if (!g_stalls || !g_song.playing)
        return;
    /* The song's frame this present is for, as the lock counts it. */
    long frame = ingame_frame() + 1 - g_song.song;
    for (int i = 0; i < g_stalls; i++) {
        if (frame == (long)(i + 1) * 20 * GAME_FPS) {
            ingame_log("pacing: a stall of %d ms at the song's frame %ld (measuring)", g_stall_ms[i], frame);
            Sleep((DWORD)g_stall_ms[i]);
        }
    }
}

/* The frame after one left unshown: its picture done on the GPU by `limit` (an event query after its draws, asked again
 * after a sleep as wait_ready asks, until then at most); 1 when it was, or when that cannot be known (no query, a lost
 * device): its present's time alone then says. */
static int picture_by(IDirect3DDevice9 *dev, LONGLONG limit)
{
    if (!g_skip_done && FAILED(IDirect3DDevice9_CreateQuery(dev, D3DQUERYTYPE_EVENT, &g_skip_done)))
        g_skip_done = NULL;
    if (!g_skip_done || FAILED(IDirect3DQuery9_Issue(g_skip_done, D3DISSUE_END)))
        return 1;
    LARGE_INTEGER now;
    for (;;) {
        /* With the commands flushed, as the frame's own wait asks: draws not yet handed over would never answer. */
        HRESULT hr = IDirect3DQuery9_GetData(g_skip_done, NULL, 0, D3DGETDATA_FLUSH);
        if (hr != S_FALSE)
            return 1;
        QueryPerformanceCounter(&now);
        /* Not done by the latest the frame may go out: it is presented as it is, and judged too late. */
        if (now.QuadPart >= limit)
            return 0;
        /* A millisecond's sleep while more than 2 ms are left, else only the rest of this thread's turn. */
        if (limit - now.QuadPart > g_frequency.QuadPart / 500)
            Sleep(1);
        else
            SwitchToThread();
    }
}

/* A frame planned to be left unshown (lock_to_music, logic.c catchup_frame), at its present: left unshown while a
 * song's music still leads, no glass panel is up, the raster position is read and the device is not lost, when the next
 * frame, started at once, can go out with its picture done before the refresh this one would have been shown at
 * (logic.c catchup_deadline, catchup_work, catchup_fits); 1 when it was.
 * The game ran it all the same: its frame number, the sound's frame and the trace count it, as a present would; the
 * chain, the layer's drawing and the real present are not made, nor counted as a frame shown. */
static int leave_unshown(IDirect3DDevice9 *dev)
{
    LARGE_INTEGER t0, t1;
    QueryPerformanceCounter(&t0);
    LONGLONG layer_cpu;
    int parts, panels;
    post_layer_cost(&layer_cpu, &parts, &panels);
    /* Where the display is now: with no raster position read there is no refresh to be sure of. */
    double phase = g_refresh_ticks ? refresh_phase(dev) : -1.0;
    if (!g_song.playing || !sound_song_playing() || panels > 0 || layer_holds_input() || phase < 0 ||
        !g_pacer.next || post_dump_at(g_presented) || IDirect3DDevice9_TestCooperativeLevel(dev) != D3D_OK) {
        /* Shown after all (a frame the measuring dump names is shown for it: its chain reads the frame number before
         * the frame is counted): the readings start again, the next try a window of frames on. */
        catchup_unfit(&g_catch);
        return 0;
    }
    /* The refresh it would have been shown at: the first after its tick, by where the display is now; the next frame's
     * time to its picture done, the GPU's part too (logic.c catchup_work). */
    LONGLONG deadline = catchup_deadline(t0.QuadPart, g_pacer.next, g_refresh_ticks, phase);
    LONGLONG work = catchup_work(jit_work(&g_work), jit_work(&g_work_gpu));
    if (!catchup_fits(t0.QuadPart, g_pacer.next, deadline, work, g_refresh_ticks)) {
        catchup_unfit(&g_catch);
        return 0;
    }
    catchup_skipped(&g_catch);
    /* A frame of the game's: its number and the sound's frame as count_present counts a game frame, and the trace's
     * (the game's present ends a frame of its calls). Its tick is the next frame's: the pacer is not moved. */
    g_presented++;
    sound_frame();
    trace_frame();
    /* Measuring: a press this frame read shows with the next frame, which the latency watch then times. */
    if (g_press_frame == g_presented)
        g_press_frame++;
    /* By pass: the game's own next frame begins here (this frame's GPU work falls in no step). */
    post_after_present(dev);
    /* The next frame starts at once (this returns now, no hold), its work counted from here; it must go out before
     * that refresh, judged at its present. */
    g_skip_deadline = deadline;
    g_after_skip = 1;
    g_started_late = 0;
    QueryPerformanceCounter(&t1);
    g_frame_start = t1.QuadPart;
    /* The time this took counts with the next frame shown, as openDMT3's own. */
    g_layer_frame += t1.QuadPart - t0.QuadPart;
    return 1;
}

/* Measuring only (g_parts, OPENDMT3_FRAME_PARTS): what each frame's time went on, a row a frame in microseconds:
 * the game's own work on the processor, the background video's part of it, the chain's and the layer's, the wait for the
 * frame before on the GPU, the wait for this frame's picture, the wait for its tick, and the rest (the present, its
 * refresh and the frame's later start). */
static LONGLONG g_parts_from, g_parts_video;

static void parts_row(LONGLONG start, LONGLONG in, LONGLONG drawn, LONGLONG previous, LONGLONG locked, LONGLONG ready,
                      LONGLONG tick, LONGLONG end)
{
    double us = 1e6 / (double)g_frequency.QuadPart;
    LONGLONG video = video_ticks();
    fprintf(g_parts, "%ld,%.3f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f\n", ingame_frame(),
            (double)(tick - g_parts_from) * us / 1000.0, (double)(in - start) * us, (double)(video - g_parts_video) * us,
            (double)(drawn - in) * us, (double)(previous - drawn) * us, (double)(ready - locked) * us,
            (double)(tick - ready) * us, (double)(end - tick) * us);
    g_parts_video = video;
}

static void parts_attach(void)
{
    char path[MAX_PATH];
    DWORD got = GetEnvironmentVariableA("OPENDMT3_FRAME_PARTS", path, sizeof path);
    if (!got || got >= sizeof path || !(g_parts = fopen(path, "w")))
        return;
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    g_parts_from = t.QuadPart;
    fputs("frame,ms,game,video,chain,previous,picture,tick,rest\n", g_parts);
}

static HRESULT STDMETHODCALLTYPE our_present(IDirect3DDevice9 *dev, const RECT *src, const RECT *dst, HWND window,
                                             const RGNDATA *dirty)
{
    LARGE_INTEGER t0, now, in, drawn;
    LONGLONG started = g_frame_start;
    QueryPerformanceCounter(&in);
    g_frames_thread = GetCurrentThreadId();
    /* The smooth line: the game's frame recorded up to here (smooth.c). */
    smooth_frame_end(dev);
    /* Measuring only: the game's frame just made, a row of the score's watch (line.c), before anything of the
     * present's own; the same frame's values (watch.c) when asked. */
    line_present(ingame_frame() + 1);
    watch_frame(ingame_frame() + 1);
    /* Measuring only: a stall of the game's own, where one is asked for. */
    stall_for_measuring();
    /* Catching up with the music where the display shows no frame sooner than its refresh: a frame planned to be left
     * unshown goes back to the game at once, unpresented, and the game's next frame takes its tick. */
    if (g_skip_next) {
        g_skip_next = 0;
        if (leave_unshown(dev))
            return D3D_OK;
    }
    /* Flipped, the whole back buffer is shown in the window: when the window changed size (to a window, or back to
     * full screen), a reset gives the back buffer its new size first, as the game's own reset would (this frame's
     * picture is lost with it: one frame of the bars' colour). */
    if (flip_device(dev) && post_running() && g_have_params && !post_client_fits()) {
        D3DPRESENT_PARAMETERS pp = g_game_params;
        /* The game knows nothing of this reset, and its targets made at the size it is drawn at live on through it:
         * that size kept (render.c knows the targets by it). */
        post_keep_render(1);
        HRESULT r = our_reset(dev, &pp);
        post_keep_render(0);
        ingame_log("flip: the window changed size: back buffer made again (0x%08lx)", (unsigned long)r);
    }
    /* The post-process chain first (its time is the frame's work; the wait below is not): what to present. With no
     * chain, the layer goes into the game's own back buffer. */
    const RECT *shown = post_present(dev);
    if (shown)
        src = shown;
    else
        post_layer_without_chain(dev);
    /* Measuring (OPENDMT3_SMOOTH_CHECK=N): every Nth frame the smooth line could draw again, its own picture kept, to
     * set its unmoved redraw beside after its present. */
    int checking = shown && smooth_check_due() && post_check_take(dev, 0);
    /* Measuring (OPENDMT3_SMOOTH_STRIP): this frame's own picture into the strip, its sub-frames' after. */
    g_strip_now = shown && smooth_on() && strip_frame(dev);
    if (g_strip_now)
        strip_picture(dev, 0);
    /* Measuring: the press mark over the picture while the game reads the button down. */
    press_mark(dev);
    /* Motion clarity: the chain's picture kept and its first sub-frame drawn, as part of the frame's own work. */
    int subs = shown && strobe_keep(dev) ? strobe_subframes() : 0;
    if (subs)
        strobe_draw(dev, 0);
    /* The previous frame done on the GPU before this one goes (at most one queued); within the frame's wait below,
     * so it delays nothing that is on time. */
    QueryPerformanceCounter(&drawn);
    wait_previous_frame(dev);
    /* The frame's work on the processor ends here; the locks set its tick from now. */
    QueryPerformanceCounter(&t0);
    /* The recent frames' work, for a frame left unshown (whether or not frames start just in time): from the game's
     * control back to now, as the clock counts it; and the chain's time on the GPU, where its timestamps time it (the
     * reading four frames old, as the safety net reads it). */
    if (g_frame_start)
        jit_frame(&g_work, t0.QuadPart - g_frame_start, 1, 0);
    LONGLONG chain_cpu;
    double chain_us;
    int chain_passes;
    post_cost(&chain_cpu, &chain_us, &chain_passes);
    if (chain_us >= 0)
        jit_frame(&g_work_gpu, (LONGLONG)(chain_us * (double)g_frequency.QuadPart / 1e6), 1, 0);
    /* The native rate: the next frame's rate by the game's state now (a song state at the display's refresh). */
    native_switch();
    /* Locked to the music while a song plays: the next tick moved towards the music's clock. */
    lock_to_music(t0.QuadPart);
    /* VSync on: the tick kept in the middle of a refresh, read where the display is now against how long until the
     * tick (the display's phase at the tick is now's phase plus that time). */
    if (g_refresh_ticks && g_pacer.next) {
        double phase = refresh_phase(dev);
        /* Whether the raster position was read: the catch-up keeps to the display only with it (fixed_display). */
        g_phase_ok = phase >= 0;
        if (phase >= 0) {
            double until = (double)(g_pacer.next - t0.QuadPart) / (double)g_refresh_ticks;
            double at_tick = phase + (until > 0 ? until : 0);
            at_tick -= floor(at_tick);
            if (at_tick < g_phase_min)
                g_phase_min = at_tick;
            if (at_tick > g_phase_max)
                g_phase_max = at_tick;
            g_pacer.next += display_lock_step(at_tick, g_refresh_ticks);
        }
    }
    /* Started just in time: this frame's own picture done on the GPU, until its tick as the locks have just set it at
     * most (waiting to the tick before they moved it would send the frame late), its work up to t0 counted. */
    LARGE_INTEGER locked, ready;
    QueryPerformanceCounter(&locked);
    jit_measure(dev, t0.QuadPart);
    /* The frame after one left unshown: the latest it may go out to take over that refresh (a sixteenth of one, 1 ms at
     * 60 Hz, before its turn), and whether its picture is done on the GPU by then (waited for until then at most: its
     * GPU work and the skipped frame's went into one refresh). */
    LONGLONG skip_limit = 0;
    int skip_ready = 1;
    if (g_after_skip && g_song.playing) {
        skip_limit = g_skip_deadline - (g_refresh_ticks ? g_refresh_ticks : g_pacer.period) / 16;
        skip_ready = picture_by(dev, skip_limit);
    }
    QueryPerformanceCounter(&ready);
    /* Even pacing: each frame leaves on its tick (60 a second, a song state's at the native rate), waited for from now
     * (the picture's wait above may have taken part of it, or all). */
    LONGLONG wait = pacer_wait(&g_pacer, ready.QuadPart);
    /* The native rate: the next frame's 60 Hz ticks and the HUD's step by its tick, now set (native.c). */
    native_next(g_pacer.next, g_pacer.period, g_frequency.QuadPart);
    g_waited = wait > 0;
    if (wait > 0)
        wait_ticks(wait);
    QueryPerformanceCounter(&now);
    /* The frame after one left unshown: it took over that refresh only if it goes out by then with its picture done;
     * later, the skip may have won nothing (logic.c catchup_after). */
    if (skip_limit) {
        int in_time = skip_ready && now.QuadPart <= skip_limit;
        catchup_after(&g_catch, in_time);
        if (!in_time && g_catch.late_song == CATCHUP_LATE)
            ingame_log("pacing: %d frames after one left unshown too late for their refresh in this song: none left "
                       "unshown in the rest of it", CATCHUP_LATE);
    }
    count_present(now.QuadPart, 1);
    /* Measuring only: the device's texture memory left, every ten seconds. */
    memory_watch_device(dev, now.QuadPart);
    /* Counted (and not judged by the safety net): the next is a frame as any. */
    g_after_skip = 0;
    trace_frame();
    /* The cost of this frame's own work (the waits for the picture and for the frame's tick are not work), kept for the
     * counter's line: with no wait for the tick, the locks' time and the time from the picture's wait to now too. */
    LARGE_INTEGER t1;
    QueryPerformanceCounter(&t1);
    g_layer_frame += (t1.QuadPart - now.QuadPart) +
                     (wait > 0 ? 0 : (locked.QuadPart - t0.QuadPart) + (now.QuadPart - ready.QuadPart));
    g_layer_sum += g_layer_frame;
    if (g_layer_frame > g_layer_max)
        g_layer_max = g_layer_frame;
    g_layer_frame = 0;
    /* Measuring only: the refresh after the present asked for, to come back at (OPENDMT3_VBLANK=wait). */
    LONGLONG vblank = vblank_due(dev, now.QuadPart);
    /* Measuring only (OPENDMT3_PRESENT_EVERY): a frame not handed to the display goes back to the game as if shown, its
     * work, its waits (the refresh's above too) and its event as ever. */
    HRESULT hr = present_handed(present_every(), g_presented) ? present_now(dev, src, dst, window, dirty, 1) : D3D_OK;
    if (vblank) {
        /* Back at that refresh, not sooner (a present that took longer comes back when it does). */
        QueryPerformanceCounter(&t1);
        if (vblank > t1.QuadPart)
            wait_ticks(vblank - t1.QuadPart);
    }
    /* Motion clarity: the frame's other sub-frames, each in the next refresh. */
    if (SUCCEEDED(hr) && subs > 1)
        present_subframes(dev, now.QuadPart, subs, src, dst, window, dirty);
    /* Measuring: the frame drawn again unmoved, through the same chain, against its own picture. */
    if (SUCCEEDED(hr) && checking)
        smooth_check(dev);
    /* The smooth line: the frame drawn again at each refresh before the game's next frame, the line where it is then
     * (only through the chain: its picture is what is presented). Measuring: the frame's own picture a row first. */
    if (SUCCEEDED(hr) && shown && smooth_on()) {
        LARGE_INTEGER t2;
        QueryPerformanceCounter(&t2);
        smooth_presented(now.QuadPart);
        smooth_watch_begin();
        smooth_watch_row(ingame_frame(), 0, now.QuadPart, t0.QuadPart, ready.QuadPart, t2.QuadPart);
        smooth_subframes(dev, now.QuadPart, dst, window, dirty);
        smooth_watch_end();
    }
    /* The event the next frame waits for, then the press measured on this frame (measuring only). */
    mark_frame_done(dev);
    /* By pass (OPENDMT3_PASS_TIMES=on): the game's own next frame begins here. */
    post_after_present(dev);
    press_done(dev, now.QuadPart);
    /* The menu or the question open during a song: the game held still here until it closes. A frame planned to be left
     * unshown is shown after it (the readings start again). */
    if (SUCCEEDED(hr) && layer_hold_wanted()) {
        if (g_skip_next) {
            g_skip_next = 0;
            catchup_unfit(&g_catch);
        }
        hold_still(dev, window, dst, dirty);
    }
    /* A background video's frame made ahead, into its textures (video.c). */
    video_between();
    /* The game's next frame held back until just before its tick, so the input it reads first is that much newer; its
     * start is where its work is counted from. */
    jit_rest();
    QueryPerformanceCounter(&t1);
    g_frame_start = t1.QuadPart;
    if (g_parts && started)
        parts_row(started, in.QuadPart, drawn.QuadPart, t0.QuadPart, locked.QuadPart, ready.QuadPart, now.QuadPart,
                  t1.QuadPart);
    /* The smooth line wanted since the device was made (a reset or the game's screen's new rate took the display above
     * 61 Hz): attached here, before the next frame is recorded (once a process, as at the device's making). */
    if (!smooth_on() && smooth_wanted())
        smooth_attach(dev, g_device_flip);
    /* The smooth line: the game's next frame recorded from here. */
    smooth_frame_start(dev);
    return hr;
}

/* The device's own reset: 9Ex's for the flipped one (it keeps every resource), the real Reset otherwise. */
static HRESULT reset_device(IDirect3DDevice9 *dev, D3DPRESENT_PARAMETERS *pp)
{
    return flip_device(dev) ? (HRESULT)flip_reset(dev, pp) : real_reset(dev, pp);
}

static HRESULT STDMETHODCALLTYPE our_reset(IDirect3DDevice9 *dev, D3DPRESENT_PARAMETERS *pp)
{
    /* A reset may change the interval (the game going between window and full screen). */
    if (pp) {
        take_parameters(pp);
        g_game_params = *pp;
        g_have_params = 1;
    }
    /* The flipped swap chain's statistics start again with it. */
    if (flip_device(dev))
        flip_before_reset();
    /* The queries go before a reset, as every object of the device's own memory does; made again at the next frame. */
    if (g_frame_done) {
        IDirect3DQuery9_Release(g_frame_done);
        g_frame_done = NULL;
        g_frame_done_issued = 0;
    }
    if (g_latency_done) {
        IDirect3DQuery9_Release(g_latency_done);
        g_latency_done = NULL;
    }
    if (g_ready) {
        IDirect3DQuery9_Release(g_ready);
        g_ready = NULL;
    }
    if (g_skip_done) {
        IDirect3DQuery9_Release(g_skip_done);
        g_skip_done = NULL;
    }
    /* The background videos' textures of ours (video.c). */
    video_before_reset();
    /* The layer's own state block (drawn without the chain) goes too, and motion clarity's kept pictures. */
    post_layer_before_reset();
    strobe_release();
    /* The smooth line's record holds the game's objects, the device's default ones among them: let go of first; and
     * the strip's copies (measuring), lost with a reset, said. */
    smooth_reset();
    if (g_strip_n) {
        ingame_log("smooth: the strip's %d copies let go before a reset, not written", g_strip_n);
        strip_drop();
    }
    HRESULT hr;
    if (!post_running() || !pp) {
        hr = reset_device(dev, pp);
    } else {
        /* The chain's objects go first (a reset fails while any default-pool object is alive), Direct3D gets our back
         * buffer's parameters again for the window as it is now, and the objects come back after. */
        post_before_reset(dev);
        D3DPRESENT_PARAMETERS ours = *pp;
        if (!post_prepare(&ours, layer_window(), 0)) {
            hr = reset_device(dev, pp);
        } else {
            hr = reset_device(dev, &ours);
            post_after_reset(dev, hr);
        }
    }
    /* The display's mode may have changed with it (the display lock's refresh, and the native rate with it). */
    if (SUCCEEDED(hr)) {
        take_refresh(dev);
        native_attach(g_mode_hz, g_mode_exact, g_own_clock, motion_running(), screen_now());
    }
    return hr;
}

/* Put a method of the device's table to ours, keeping the real one in *real (once: a second device shares it). */
static void hook_method(IDirect3DDevice9 *dev, int index, void *ours, void **real, const char *name)
{
    void *was = patch_method(dev, index, ours, name);
    if (was)
        *real = was;
}

static HRESULT STDMETHODCALLTYPE our_create_device(IDirect3D9 *d3d, UINT adapter, D3DDEVTYPE type, HWND focus,
                                                   DWORD flags, D3DPRESENT_PARAMETERS *pp, IDirect3DDevice9 **out)
{
    HWND game = pp && pp->hDeviceWindow ? pp->hDeviceWindow : focus;
    /* The post-process chain asks Direct3D for its own back buffer (the window's monitor's size); the game's
     * parameters stay as it wrote them, so whatever it reads back of them is what it asked for. */
    D3DPRESENT_PARAMETERS ours;
    int chain = 0, flip = 0;
    if (pp) {
        ours = *pp;
        /* The flip model where it is chosen and the window is over its whole monitor: the chain's back buffer then the
         * client's size and flipped. */
        flip = flip_wanted(pp, game);
        post_flip(flip);
        chain = post_prepare(&ours, game, 1);
        g_game_params = *pp;
        g_have_params = 1;
    }
    HRESULT hr = E_FAIL;
    if (flip && chain) {
        hr = (HRESULT)flip_create_device(adapter, (int)type, focus, flags, &ours, out);
        if (FAILED(hr)) {
            /* Not made so: the copy model's back buffer, on the game's own Direct3D, as before. */
            post_flip(0);
            ours = *pp;
            chain = post_prepare(&ours, game, 0);
            flip = 0;
        }
    } else {
        flip = 0;
        post_flip(0);
    }
    if (!flip)
        hr = real_create_device(d3d, adapter, type, focus, flags, chain ? &ours : pp, out);
    if (FAILED(hr) && chain) {
        /* Not with ours: as the game asked, with no chain. */
        ingame_log("post: the device was not made with the chain's back buffer (0x%08lx): as the game asked",
                   (unsigned long)hr);
        chain = 0;
        hr = real_create_device(d3d, adapter, type, focus, flags, pp, out);
    }
    if (FAILED(hr) || !out || !*out)
        return hr;
    /* Even pacing takes the client's own limiter out only now, when our clock is sure to run at each present. */
    if (g_settings.even_pacing && !g_own_clock)
        g_own_clock = take_out_limiter();
    /* The score's clock read turned to openDMT3's (clock.c), which a hold holds: once, at the first device. */
    clock_attach(g_own_clock, g_settings.music_lock && g_own_clock);
    /* The game's FREE PLAY left out (freeplay.c): once, at the first device, before anything is drawn. */
    freeplay_attach();
    if (pp)
        take_parameters(pp);
    take_refresh(*out);
    /* The native rate at the display's refresh (native.c). */
    native_attach(g_mode_hz, g_mode_exact, g_own_clock, motion_running(), screen_now());
    guard_start(&g_guard);
    /* Present (17) and Reset (16) in IDirect3DDevice9's table. */
    hook_method(*out, 17, (void *)our_present, (void **)&real_present, "Present");
    hook_method(*out, 16, (void *)our_reset, (void **)&real_reset, "Reset");
    /* The chain's objects and its turning of the game's back buffer; if they cannot be made, the device goes back to
     * the game's own parameters (nothing of the game's is on it yet). */
    if (chain && !post_attach(*out)) {
        D3DPRESENT_PARAMETERS back = *pp;
        post_flip(0);
        reset_device(*out, &back);
    }
    /* The game's score watched, when asked (line.c, measuring only), then the audio offset's lag of the chart, when one
     * is set (score.c): both follow the score player's update, turned once. */
    line_attach(*out);
    score_offset(g_settings.audio_offset);
    /* The judgement line drawn between the score's ticks (place.c). */
    place_attach();
    /* Presses made by the layer to see how the game judges them, and another chart for the score to load, when asked
     * (press.c, chart.c, measuring only). */
    press_attach();
    chart_attach();
    /* The smooth line where it is wanted (smooth_wanted): the game's frames recorded and its line's draw followed
     * (smooth.c). */
    g_device_flip = flip;
    if (smooth_wanted())
        smooth_attach(*out, flip);
    /* How the game draws, for study, when asked (after ours, so it sees the game's own calls). */
    trace_attach(*out, pp, flags);
    ingame_log("picture: device made for window %p", (void *)game);
    layer_attach(game);
    return hr;
}

static IDirect3D9 *WINAPI our_d3d(UINT version)
{
    IDirect3D9 *d3d = real_d3d(version);
    /* The flip model, when chosen: Direct3D 9Ex made beside the game's own, for its device (flip.c). */
    if (d3d)
        flip_attach_d3d();
    if (d3d) {
        /* CreateDevice is entry 16 of IDirect3D9's table. */
        void *was = patch_method(d3d, 16, (void *)our_create_device, "CreateDevice");
        if (was)
            real_create_device = (CreateDeviceFn)was;
    }
    return d3d;
}

/* ----------------------------------------------------------------------------------- the methods in the tables */

/* The methods openDMT3 put in Direct3D's tables, looked at (methods.c): every one Direct3D filled in again put back
 * as openDMT3's, said in the log the first time for each entry (and its 10th, 100th...). */
static void look_at_methods(void)
{
    MethodBack back[8];
    int noted = 0;
    if (!methods_check(back, 8, &noted))
        return;
    for (int i = 0; i < noted; i++)
        ingame_log("picture: Direct3D's table entry %d (%s) was filled in again by frame %ld, holding %p: openDMT3's "
                   "put back (%ld time%s)", back[i].index, back[i].name, ingame_frame(), back[i].held, back[i].times,
                   back[i].times == 1 ? "" : "s");
}

/* The game's frames that reached no present of openDMT3's: a device whose method table was swapped for another (which
 * no look of the entries can see) leaves the game's frames unpaced; said once, after five seconds of them. */
static LONG g_presents_seen;
static int g_frames_unpresented, g_said_unpresented;
static void presents_watched(void)
{
    LONG now = g_presented;
    if (now != g_presents_seen) {
        g_presents_seen = now;
        g_frames_unpresented = 0;
        return;
    }
    /* Before the first present (the game's start) the frames have nothing to reach. */
    if (now > 0 && ++g_frames_unpresented == 300 && !g_said_unpresented) {
        g_said_unpresented = 1;
        ingame_log("picture: 300 frames of the game's with no present through openDMT3's after frame %ld (its device "
                   "lost, or its method table swapped)", now);
    }
}

/* The game's GetActiveWindow: asked once at the start of every frame, whether its window is the active one or not
 * (GetKeyboardState only while it is: its FUN_0070f390). */
typedef HWND(WINAPI *ActiveGet)(void);
static ActiveGet real_active;

static HWND WINAPI our_active(void)
{
    LARGE_INTEGER t0, t1;
    QueryPerformanceCounter(&t0);
    /* Direct3D's tables first, before the frame's own draws and its present. */
    look_at_methods();
    presents_watched();
    /* Measuring only: what the game holds after its last read of the touch screen. */
    touch_frame();
    QueryPerformanceCounter(&t1);
    /* Its time counts with the frame's openDMT3 time (once a frame). */
    ingame_cost(t1.QuadPart - t0.QuadPart);
    return real_active();
}

/* --------------------------------------------------------------------------------------------- the keyboard */

static BOOL WINAPI our_keys(PBYTE keys)
{
    BOOL ok = real_keys(keys);
    LARGE_INTEGER t0, t1;
    QueryPerformanceCounter(&t0);
    /* Measuring input latency: the first frame whose read sees a press. */
    if (ok && keys)
        press_seen(keys);
    /* The game's view of the keys while the layer holds them (logic.c hold_keys). */
    if (ok && keys)
        g_keys_waiting = hold_keys(keys, layer_holds_input(), g_keys_waiting);
    /* The press mark follows the button as the game reads it this frame (measuring only). */
    if (ok && keys)
        g_mark_down = (keys[VK_LBUTTON] & 0x80) != 0;
    /* The touch screen's one point of the mouse is the button as the game reads it, the overlay's hold applied. */
    if (ok && keys)
        touch_keys(keys);
    /* A second look at the methods in Direct3D's tables (the frame's first, GetActiveWindow's, may be a client's that
     * calls it elsewhere). */
    look_at_methods();
    QueryPerformanceCounter(&t1);
    /* Its cost counts with the frame's (the game reads the keys once a frame). */
    ingame_cost(t1.QuadPart - t0.QuadPart);
    return ok;
}

/* ------------------------------------------------------------------------------------------- the game's pointer */

/* The game reads its pointer with GetCursorPos through the display fix's helper (opendmt3/core/cabinet/display.py,
 * hook_gcp), which takes the client's origin off and scales from the client's size to 1280x768: right for a picture
 * that fills the client, off by the bars and the scale when the game's shape is kept, and a pixel early where a screen
 * pixel's centre lies past a game pixel's edge. The point it is handed is turned so that its sums give the game pixel
 * under the pointer's pixel in the picture as the chain placed it (logic.c pointer_for_game); only in the client the
 * fix is in (its first call site calls the helper), whose sums these are. */
typedef BOOL(WINAPI *CursorGet)(LPPOINT);
static CursorGet real_cursor;
/* Whether the display fix's helper is in the game (-1: not looked yet); the window its sums use (its own variable). */
static int g_fix_in = -1;
#define FIX_CALL_SITE 0x70ECC7u
#define FIX_HELPER 0x19E63400u
#define FIX_WINDOW 0x19A0BC18u
/* The last client point logged (measuring only: OPENDMT3_POINTER_LOG). */
static int g_pointer_log = -1;
static POINT g_pointer_logged = {-100000, -100000};

/* Memory of the game's image that can be read (a client without the fix may not have these addresses at all). */
static int readable(DWORD at, DWORD size)
{
    MEMORY_BASIC_INFORMATION m;
    if (!VirtualQuery((const void *)(uintptr_t)at, &m, sizeof m) || m.State != MEM_COMMIT ||
        (m.Protect & (PAGE_NOACCESS | PAGE_GUARD)))
        return 0;
    return at + size <= (DWORD)(uintptr_t)m.BaseAddress + (DWORD)m.RegionSize;
}

static BOOL WINAPI our_cursor(LPPOINT p)
{
    BOOL ok = real_cursor(p);
    if (!ok || !p)
        return ok;
    /* Looked for once: a call (E8) to the helper at the fix's first call site. */
    if (g_fix_in < 0) {
        const BYTE *at = (const BYTE *)(uintptr_t)FIX_CALL_SITE;
        LONG rel = 0;
        if (readable(FIX_CALL_SITE, 5) && at[0] == 0xE8)
            memcpy(&rel, at + 1, sizeof rel);
        g_fix_in = rel && (DWORD)(FIX_CALL_SITE + 5 + (DWORD)rel) == FIX_HELPER && readable(FIX_WINDOW, 4);
        ingame_log("pointer: %s", g_fix_in ? "the display fix's helper reads it: turned to the picture's place"
                                           : "no display fix in this client: left as it is");
    }
    if (!g_fix_in)
        return ok;
    /* The window the helper's sums use, its client size, and the pointer there. */
    HWND w = *(HWND volatile *)(uintptr_t)FIX_WINDOW;
    POINT c = *p;
    RECT rc;
    if (!w || !ScreenToClient(w, &c) || !GetClientRect(w, &rc) || rc.right <= 0 || rc.bottom <= 0)
        return ok;
    /* The picture's place (no chain: the whole client, Direct3D's own stretch). */
    PicRect r;
    post_picture(&r.x, &r.y, &r.w, &r.h);
    if (r.w <= 0 || r.h <= 0) {
        r.x = r.y = 0;
        r.w = rc.right;
        r.h = rc.bottom;
    }
    int qx, qy;
    pointer_for_game(c.x, c.y, rc.right, rc.bottom, r, &qx, &qy);
    POINT q = {qx, qy};
    if (!ClientToScreen(w, &q))
        return ok;
    *p = q;
    /* Measuring: each new client point and the game pixel the helper's sums make of it. */
    if (g_pointer_log < 0) {
        char v[4];
        g_pointer_log = GetEnvironmentVariableA("OPENDMT3_POINTER_LOG", v, sizeof v) > 0;
    }
    if (g_pointer_log && (c.x != g_pointer_logged.x || c.y != g_pointer_logged.y)) {
        int gx, gy;
        game_from_client(qx, qy, rc.right, rc.bottom, &gx, &gy);
        ingame_log("pointer: client %ld,%ld of %ldx%ld, the picture %d,%d %dx%d: the game's pixel %d,%d", c.x, c.y,
                   rc.right, rc.bottom, r.x, r.y, r.w, r.h, gx, gy);
        g_pointer_logged = c;
    }
    return ok;
}

/* ------------------------------------------------------------------------------------------------- attaching */

/* Turn every import we replace; logs what it found. Returns how many slots were changed. */
static int hook_all(void)
{
    HMODULE game = GetModuleHandleA(NULL);
    HMODULE dsound = GetModuleHandleA("dsound.dll"), d3d9 = GetModuleHandleA("d3d9.dll");
    HMODULE user32 = GetModuleHandleA("user32.dll");
    /* The real functions: only from modules the game already has (loading one here, in DllMain, is not allowed). */
    real_ds8 = dsound ? (DsCreate8)(void *)GetProcAddress(dsound, "DirectSoundCreate8") : NULL;
    real_ds = dsound ? (DsCreate)(void *)GetProcAddress(dsound, "DirectSoundCreate") : NULL;
    real_d3d = d3d9 ? (D3dCreate)(void *)GetProcAddress(d3d9, "Direct3DCreate9") : NULL;
    real_keys = user32 ? (KeysGet)(void *)GetProcAddress(user32, "GetKeyboardState") : NULL;
    real_cursor = user32 ? (CursorGet)(void *)GetProcAddress(user32, "GetCursorPos") : NULL;
    real_active = user32 ? (ActiveGet)(void *)GetProcAddress(user32, "GetActiveWindow") : NULL;
    int sound = ingame_patch_imports(game, (void *)real_ds8, (void *)our_ds8) + ingame_patch_imports(game, (void *)real_ds, (void *)our_ds);
    int picture = ingame_patch_imports(game, (void *)real_d3d, (void *)our_d3d);
    int keys = ingame_patch_imports(game, (void *)real_keys, (void *)our_keys);
    int pointer = ingame_patch_imports(game, (void *)real_cursor, (void *)our_cursor);
    int frame = ingame_patch_imports(game, (void *)real_active, (void *)our_active);
    /* The game's background videos, decoded ahead of its frames (video.c). */
    int video = video_attach(game);
    ingame_log("hooks: sound %d, picture %d, keys %d, pointer %d, frame %d, video %d", sound, picture, keys, pointer,
               frame, video);
    return sound + picture + keys + pointer + frame;
}

/* The measurement of whether the game's speed follows its frame rate: the client's limiter out and no clock of ours
 * (OPENDMT3_INGAME_UNLOCK; never set by the launcher). */
static void unlock_measure(void)
{
    char value[4];
    if (GetEnvironmentVariableA("OPENDMT3_INGAME_UNLOCK", value, sizeof value) && take_out_limiter())
        ingame_log("unlock: the client's 60 a second limiter taken out (measurement only)");
}

void ingame_attach(HMODULE module)
{
    g_module = module;
    settings_default(&g_settings);
    /* Each of the launcher's choices from its variable (none: the defaults). */
    /* (logic.c's list: the chip's corner was missing from the one kept here, so the launcher's Position never reached
     * the layer.) */
    const char *const *names = SETTINGS_NAMES;
    for (int i = 0; i < SETTINGS_COUNT; i++) {
        char value[128];
        DWORD got = GetEnvironmentVariableA(names[i], value, sizeof value);
        if (got && got < sizeof value)
            settings_read(&g_settings, names[i], value);
    }
    char device[39];
    format_guid(g_settings.device, device);
    ingame_log("start: language %s, cursor %s, pacing %s, frame rate chip %s, sound device %s, upscale %s, sharpness %d, "
               "anti-aliasing %s, audio offset %d ms, motion clarity %s", g_settings.korean ? "ko" : "en",
               g_settings.cursor ? "ours" : "the game's",
               g_settings.music_lock ? "music" : g_settings.even_pacing ? "even" : "the client's own",
               g_settings.show_fps ? "on" : "off",
               g_settings.has_device ? device : "default", UPSCALE_NAMES[g_settings.upscale], g_settings.sharpness,
               AA_NAMES[g_settings.antialiasing], g_settings.audio_offset,
               g_settings.motion == MOTION_CRT   ? "crt"
               : g_settings.motion == MOTION_BFI ? "bfi"
                                                 : "off");
    if (tone_set(&g_settings.tone))
        ingame_log("start: the picture's tone: brightness %d, contrast %d, saturation %d, gamma %d",
                   g_settings.tone.brightness, g_settings.tone.contrast, g_settings.tone.saturation,
                   g_settings.tone.gamma);
    if (g_settings.textures_2x)
        ingame_log("start: the game's own pictures enlarged 2x while it is drawn at the screen's size");
    QueryPerformanceFrequency(&g_frequency);
    /* Motion clarity: the choice, which takes effect where the display's refresh allows (take_refresh). */
    strobe_choose(g_settings.motion);
    /* Measuring only: every frame's length into a file. */
    char series[MAX_PATH];
    DWORD got_series = GetEnvironmentVariableA("OPENDMT3_INGAME_FRAMES", series, sizeof series);
    if (got_series && got_series < sizeof series)
        g_series = fopen(series, "w");
    /* Measuring only: the process's room, from the start (before the game has a device) on, from a thread of its own. */
    char watch[8];
    if (GetEnvironmentVariableA("OPENDMT3_MEMORY_WATCH", watch, sizeof watch) > 0) {
        g_memory_watch = 1;
        HANDLE t = CreateThread(NULL, 0, memory_watch, NULL, 0, NULL);
        if (t)
            CloseHandle(t);
    }
    g_hooked = hook_all() > 0;
    /* The client's file calls: openDMT3's own files in the game's place (files.c), before the client opens any. */
    files_attach();
    unlock_measure();
    parts_attach();
    /* Measuring only: values of the game's memory a frame (watch.c), when asked. */
    watch_attach();
}

void ingame_hook_late(void)
{
    /* Once is enough: a slot already ours no longer holds the real address. */
    if (g_hooked)
        return;
    g_hooked = 1;
    hook_all();
}
