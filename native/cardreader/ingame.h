/*
 * The in-game layer inside openDMT3's CRT_R1.dll: what its Windows parts share.
 *
 *   hooks.c  the game's imports turned to ours (DirectSound, Direct3D 9, the keyboard's state, the pointer, the
 *            frame's first call), the frame limit, the frame counter, holding the game still, and the log
 *   methods.c  the methods put in Direct3D's tables, watched each frame and put back if Direct3D fills a table again
 *   layer.c  the bar, the menu, the question, the toast and the frame rate chip: their state, the mouse and the keys
 *            over the game's window, the cursor, quitting
 *   touch.c  the touch screen openDMT3's multiDLL.dll hands the game: the fingers on its window and the mouse
 *   post.c   the post-process chain, which draws the layer's parts over the game at the window's size
 *   text.c   the words (GDI)
 *   look.c, logic.c, paint.c, contacts.c  the pictures and the decisions, with no Windows calls (the native tests run
 *            them)
 */
#ifndef OPENDMT3_INGAME_H
#define OPENDMT3_INGAME_H

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include "logic.h"
#include "look.h"

/* The launcher's choices, read once when the DLL is loaded. */
extern Settings g_settings;
/* This DLL's own module (its folder holds the font the setup copies beside it). */
extern HMODULE g_module;

/* Called from DllMain: read the settings and turn the game's imports to ours. */
void ingame_attach(HMODULE module);
/* Turn the imports again if DllMain came before the game's imports were bound (called from the card reader's
 * first calls; does nothing once done). */
void ingame_hook_late(void);
/* One line in the in-game log (OPENDMT3_INGAME_LOG; nothing when it is not set). */
void ingame_log(const char *fmt, ...);
/* The path of the file `name` beside this DLL (in openDMT3's folder), wide, in `out` (room for `room` units); 0 when it
 * does not fit. */
int ingame_beside(const WCHAR *name, WCHAR *out, size_t room);
/* Put `ours` in every slot of `module`'s import table that holds `real`; how many slots were changed. */
int ingame_patch_imports(HMODULE module, void *real, void *ours);
/* The client's file calls turned to openDMT3's (files.c): its own files in the game's place, from the list beside the
 * DLL; called once from ingame_attach. */
void files_attach(void);

/* How the game draws, into the log, when OPENDMT3_INGAME_TRACE is set (trace.c): from its device's creation, and at
 * each frame. */
void trace_attach(void *device, const void *parameters, DWORD flags);
void trace_frame(void);

/* Time openDMT3's own code took in this frame, added by each hook that runs once a frame (the counter's line). */
void ingame_cost(LONGLONG ticks);

/* The post-process chain (post.c). Direct3D's types are named as structures, so this header needs no Direct3D one. */
struct IDirect3DDevice9;
struct _D3DPRESENT_PARAMETERS_;
/* Before the device is made (creating 1) or reset (0): whether the chain runs; if so the parameters are changed to the
 * real back buffer's (the window's monitor's size, copied, no depth surface or samples of Direct3D's own). */
int post_prepare(struct _D3DPRESENT_PARAMETERS_ *pp, HWND window, int creating);
/* The device was made with those parameters: the chain's objects, the game's draws turned to its proxy. 0 when it
 * could not be set up (the caller then resets the device to the game's own parameters). */
int post_attach(struct IDirect3DDevice9 *dev);
/* Around the game's reset: ours released before, made again after (0: the chain went off). */
void post_before_reset(struct IDirect3DDevice9 *dev);
int post_after_reset(struct IDirect3DDevice9 *dev, long reset_result);
/* At each present: the passes; the source rectangle to present (NULL: the game's own present, untouched). */
const RECT *post_present(struct IDirect3DDevice9 *dev);
/* A sub-frame of the frame post_present last ran (the smooth line): the game's frame drawn again in its target since,
 * through the same chain, with that frame's layer parts over it (no timestamps, no costs, no layer prepared again);
 * the rectangle to present, NULL when that frame did not run the chain to its end. */
const RECT *post_present_again(struct IDirect3DDevice9 *dev);
/* The picture's GPU time by pass (OPENDMT3_PASS_TIMES=on): just after each present, the oldest frame's timestamps read
 * and the game's own next frame begun (post.c); every two seconds, the medians into the in-game log and, every ten,
 * into the launcher's note beside this DLL. */
void post_after_present(struct IDirect3DDevice9 *dev);
/* Measuring only: whether the frame numbered `frame` is one OPENDMT3_POSTFX_DUMP_AT names for a dump (with the dump
 * folder set): such a frame is never left unshown, so its dump is made. */
int post_dump_at(long frame);
void post_pass_times_line(void);
/* This frame's cost of the passes: CPU in counter ticks, the GPU's in microseconds (-1: not known), how many. */
void post_cost(LONGLONG *cpu_ticks, double *gpu_us, int *passes);
/* Whether the chain is running. */
int post_running(void);
/* The layer's own CPU time this frame (counter ticks, inside the chain's), how many of its parts it drew, and how many
 * of those were glass panels (not the chip): frames with a panel are left out of the safety net's judgement. The
 * chain's own cost (post_cost) leaves the layer's out. */
void post_layer_cost(LONGLONG *cpu_ticks, int *parts, int *panels);
/* For what openDMT3 draws over the chain's picture before a present (the press mark, motion clarity's sub-frames):
 * the real back buffer the chain draws into (no reference added; NULL while no chain runs) and the client's size the
 * last frame was presented at; and the device's target set to it (ours 1, through the device's own SetRenderTarget,
 * no depth surface) or back to the game's (0: its proxy and its depth surface). */
struct IDirect3DSurface9;
struct IDirect3DSurface9 *post_back_buffer(int *w, int *h);
void post_target(struct IDirect3DDevice9 *dev, int ours);
/* Motion clarity (strobe.c): the choice (MOTION_*, from the settings), the display's refresh and whether VSync is on
 * (from the device's mode: sub-frames only at a whole multiple of 60 Hz from 120 up, with VSync), how many sub-frames a
 * game frame then has (0: off), this frame's picture kept with its first sub-frame to come (0 when it is not: no chain,
 * off), sub-frame k drawn into the back buffer, and the default pool's objects let go before a reset. */
void strobe_choose(int mode);
void strobe_refresh(int hz, int vsync);
int strobe_subframes(void);
int strobe_keep(struct IDirect3DDevice9 *dev);
void strobe_draw(struct IDirect3DDevice9 *dev, int k);
void strobe_release(void);
/* Measuring (OPENDMT3_STROBE_WATCH): this frame is one whose sub-frames are read back and logged. */
int strobe_watched(void);
/* The flip model (flip.c, OPENDMT3_FLIP_MODEL=on): Direct3D 9Ex made beside the game's Direct3D 9 when the choice is
 * on; whether the game's device should be flipped (its window windowed over its whole monitor); the device made so
 * (with present statistics; the managed pool's resources then made in the default pool, dynamic), 0 or a failure to
 * fall back on; whether a device is that one; its reset (9Ex's own, which keeps every resource); after each present,
 * its statistics read; every two seconds a line, and whether the display follows the frames (a variable refresh rate:
 * single presents a refresh apart where its mode gives each frame `refreshes_a_frame`); before a reset, the swap chain
 * let go. post.c: the back buffer made the client's size and flipped (post_flip before post_prepare), and whether the
 * client is still that size. */
struct _D3DPRESENT_PARAMETERS_;
void flip_attach_d3d(void);
int flip_wanted(const struct _D3DPRESENT_PARAMETERS_ *pp, HWND window);
long flip_create_device(UINT adapter, int type, HWND focus, DWORD flags, struct _D3DPRESENT_PARAMETERS_ *pp,
                        struct IDirect3DDevice9 **out);
int flip_device(struct IDirect3DDevice9 *dev);
long flip_reset(struct IDirect3DDevice9 *dev, struct _D3DPRESENT_PARAMETERS_ *pp);
void flip_after_present(void);
void flip_summary(int refreshes_a_frame);
int flip_follows_frames(void);
void flip_before_reset(void);
void post_flip(int on);
int post_client_fits(void);
/* Around a reset of openDMT3's own (the flip model's, for a window that changed size): the size the game is drawn at
 * kept through it (1 before, 0 after). */
void post_keep_render(int on);
/* Where the game's picture is in the window's client area (logic.c picture_rect), as the chain placed it at its last
 * present; w and h 0 while no chain runs (Direct3D's own stretch: the picture fills the client). */
void post_picture(int *x, int *y, int *w, int *h);
/* The safety net: the chain one step lighter from the next frame (postmath.c post_lighter), the new choice in *upscale
 * and *aa (*aa_changed: the anti-aliasing was the step); 0 when nothing lighter is left. */
int post_lighten(int *upscale, int *aa, int *aa_changed);

/* The game drawn at the picture's size in the window (render.c, OPENDMT3_RENDER=display). Direct3D's types are named
 * as structures here too. */
struct IDirect3DSurface9;
struct _D3DSURFACE_DESC;
/* The device's methods turned so the game's targets of its own size can be made at the render size and answer its own
 * size when asked (once a device; nothing changes until render_set). 0 when its tables could not be changed. */
int render_attach(struct IDirect3DDevice9 *dev);
/* The render size from now on (the game's own, or 0 x 0: every call passes as it is): the targets the game makes after
 * this at 1280x768 are made at w x h, and the back buffer it draws into is back_w x back_h (the same, or larger when
 * supersampled: the chain made it, and brings the picture in it down to w x h). */
void render_set(int w, int h, int back_w, int back_h);
/* Supersampled: the part of that back buffer the game draws into from its next frame on, from its top left; and the part
 * it draws into now. */
void render_use(int w, int h);
void render_drawn(int *w, int *h);
/* The device's viewport made that part, after the back buffer was set as the target (nothing when it is all of it). */
void render_viewport(struct IDirect3DDevice9 *dev);
/* Supersampled: the game's frame begins on the card now (its first clear; post.c times it for the safety net). */
void post_game_begins(void);
/* Supersampled: the part of the game's own drawing that is the supersampling's, in ms (negative: not known). */
double post_supersampling_ms(void);
/* Whether the game's targets are made at a render size larger than its own now. */
int render_on(void);
/* A surface's real size and kind, for the chain's own code (the game is answered its own size). */
long render_real_desc(struct IDirect3DSurface9 *s, struct _D3DSURFACE_DESC *d);
/* What the game asked of the replacements since the last call, one line into the log (nothing when none). */
void render_summary(void);
/* The study trace (trace.c) wraps some of the same methods: it hands over the game's own return address before it calls
 * on into them, and NULL after, so they judge the game's call and not the trace's. */
void render_from(const void *ret);

/* The game's own pictures twice as large (textures.c, OPENDMT3_TEXTURES=2x). The game's calls come from render.c, the
 * passes that make one are post.c's. */
struct IDirect3DTexture9;
struct IDirect3DBaseTexture9;
/* On or off, once, before the device's methods are turned; and whether it is on. */
void textures_choose(int on);
int textures_on(void);
/* Measuring: the game's own pictures drawn all the same (the larger ones made and kept). */
void textures_plain(int plain);
/* A texture of the game's was filled whole from the memory; a page of its letters was made, `size` texels each way; one
 * was unlocked, or a part of it written through its surface. */
void textures_filled(struct IDirect3DBaseTexture9 *t);
void textures_letters(struct IDirect3DTexture9 *t, int size);
void textures_written(struct IDirect3DTexture9 *t);
void textures_part_written(struct IDirect3DSurface9 *s);
/* The larger picture set for one draw in place of the one the game set, and the game's back (only after a 1). */
typedef struct {
    struct IDirect3DBaseTexture9 *texture;
    DWORD mip, bias;
} TextureDraw;
int textures_bind(struct IDirect3DDevice9 *dev, TextureDraw *was);
void textures_unbind(struct IDirect3DDevice9 *dev, TextureDraw *was);
/* At a frame's end: the next of the game's pictures to make larger in this frame (`pixels` 0 in the first question; 0 when
 * there is none), what came of it (NULL: it could not be made), and the frame over. */
typedef struct {
    struct IDirect3DTexture9 *of;
    int w, h, colour, alpha;
    int pixels;
} TextureJob;
int textures_next(TextureJob *job);
void textures_made(TextureJob *job, struct IDirect3DTexture9 *big);
void textures_frame_done(void);
/* Before a device's reset: every larger picture let go of (made again as the game draws). */
void textures_drop(void);
/* What was made and read since the last call, one line into the log (nothing when none). */
void textures_summary(void);

/* The score's clock (clock.c): the client's one read of the interrupt time, which its score player counts a song's
 * ticks on, turned to openDMT3's: the performance counter in the interrupt time's units, at a frame's count the frame's
 * own time on the frame clock, less the time the game was held still. clock_turn turns the read at `at` when it holds the
 * bytes measured (CLOCK_TURNED, also when it was turned already; CLOCK_LEFT: other bytes, nothing changed); clock_attach
 * turns the client's own, once, with a line in the log; with `own_clock` openDMT3 paces the frames, and with
 * `follow_music` the chart is kept with its song's music. clock_now is the time now with nothing taken off (100 ns
 * units); clock_held adds a hold's length to the total taken off (from the game's thread only); clock_held_total reads
 * that total. frame_due (hooks.c) is when the game's frame under way is due, in the counter's ticks: 0 where openDMT3's
 * clock does not pace it, or on another thread than the one that makes the frames; *in_time: the frame before it was done
 * before its tick and waited for it. */
enum { CLOCK_LEFT = 0, CLOCK_TURNED = 1 };
int clock_turn(void *at);
void clock_attach(int own_clock, int follow_music);
/* A song's music is about to be played from its `place` (ms): the time of its note, by the count that plays it. */
void clock_song_starts(double place);
int64_t clock_now(void);
LONGLONG frame_due(int *in_time);
void clock_held(int64_t held);
int64_t clock_held_total(void);

/* The game's FREE PLAY (freeplay.c): the copies of "     FREE  PLAY     " the client's font draws the words from, each
 * handed over by one push, made as many spaces. freeplay_turn does it to `n` places (the push's bytes at push[i], the
 * copy at text[i]) when every push is 68 and its copy's address and every copy holds the words (FREE_PLAY_OUT, also
 * when they are blank already); any other bytes at any place leave all as they are (FREE_PLAY_LEFT). freeplay_attach
 * does it to the client's own five, once, with a line in the log (OPENDMT3_FREE_PLAY=keep, measuring only, keeps
 * them). */
#define FREE_PLAY_TEXT "     FREE  PLAY     "
#define FREE_PLAY_PLACES 5
enum { FREE_PLAY_LEFT = 0, FREE_PLAY_OUT = 1 };
int freeplay_turn(BYTE *const push[], char *const text[], int n);
void freeplay_attach(void);
/* Where the client's call of the read in the score's count returns to (0 until the count is found as measured): the
 * read called from there puts the score's count back first (score_before_count) and gives the frame's time. */
extern volatile ULONG g_clock_count_return;

/* The score player's update followed (score.c): the audio offset's lag of a song's chart, and the watch's reader.
 * score_follow turns the score player's table entry its update calls after each count, once, when it holds what it
 * held in the build measured (1: followed). score_offset, with an offset (milliseconds), follows it and has the clock
 * read put the count back, all only when the client is the one measured, with a line in the log either way;
 * score_lag_ms sets the milliseconds alone (what tests use). After each count, score_counted sets the count of score
 * player `player` back by the lag and gives the count shown (the score's own in *real); score_before_count, from the
 * clock read at the next count's start, puts the count back when it still holds what was written; score_own_count
 * gives the score's own count between the two (the one it counted on its clock). score_watch hands each update's
 * counts, the score's own and the one shown, to `watch` (line.c's). */
typedef void (*ScoreWatch)(const BYTE *player, uint32_t real, uint32_t shown);
/* The last update the score's follower saw (score_seen; 0 when none yet): the score player, its own count and the one
 * shown, the counter right after it, and how many updates there have been. score_lag gives that score player's lag of
 * the audio offset as it stands and its target in ticks (0: no offset, or no such score). */
typedef struct {
    const BYTE *player;
    uint32_t real, shown;
    LONGLONG qpc;
    unsigned long updates;
} ScoreSeen;
int score_seen(ScoreSeen *out);
int score_lag(const BYTE *player, ChartLag *lag, uint32_t *target);
int score_follow(void);
void score_offset(int offset_ms);
void score_lag_ms(int offset_ms);
uint32_t score_counted(BYTE *player, uint32_t *real);
void score_before_count(BYTE *player);
uint32_t score_own_count(const BYTE *player);
void score_watch(ScoreWatch watch);
/* The judgement line drawn between the score's ticks (place.c): place_attach, once the device is made, turns the score
 * player's call of its line panel's draw when it is where it was measured (1: turned, and the smooth line may follow it),
 * with a line in the log. place_score gives the score as its last update left it (0: none playing), kept for that
 * update; place_move how much further along its row the line is than the place `panel` the game gave it, in its pixels
 * (0 where that place is not the count's); place_drawn where it was last drawn. */
struct ScoreClock;
int place_attach(void);
int place_score(struct ScoreClock *clock, ScoreSeen *seen);
float place_move(const struct ScoreClock *clock, const ScoreSeen *seen, float panel);
float place_drawn(void);
/* Presses made by the layer at a set time after each plain note, to see how the game judges them (press.c, measuring
 * only: OPENDMT3_PRESS_LATE gives the milliseconds, the values taken by the notes in turn): once the device is made,
 * the judge's two calls turned when they are where they were measured; each press's judgement into the log. */
void press_attach(void);
/* The native rate (native.c): the song states at the display's refresh. native_attach, once the display's rate (its
 * mode's whole hertz, VSync on or off; 0 without openDMT3's clock; and as exactly as its signal gives it, for the
 * line), the clock, the motion clarity running and the screen's rates as Windows gives them (for the line's step) are
 * known (again after a reset, or when the game's screen's rate changes): the rate (logic.c native_rate) and, the first
 * time one is asked for, the turns of the game's code (only as measured: else every state at 60), one line either way,
 * the launcher's note too (openDMT3-songs.txt); native_on, whether the song states run at a rate; native_frame, at each
 * present before the frame clock's wait: the rate the next frame runs at by the state the game is in (a song state's R,
 * any other 60; 0 when off); native_next, after the wait, with the next frame's time on the frame clock (its tick,
 * frames of `period`, the counter's frequency): its 60 Hz ticks for the visual players and the HUD's step;
 * native_summary, with the counter's lines, the players' runs into the log over a stretch any was kept. */
void native_attach(int refresh_hz, double refresh_exact, int own_clock, int motion, const ScreenRates *screen);
int native_on(void);
int native_frame(void);
void native_next(int64_t due, int64_t period, int64_t frequency);
void native_summary(void);
/* The game's memory read safely (watch.c): whether `n` bytes at `at` are committed and readable (the last region found
 * kept), the bytes copied when they are (1), and the kept region forgotten (at each frame: memory may have been let
 * go since). */
int game_readable(ULONG_PTR at, size_t n);
int game_read(ULONG_PTR at, void *out, size_t n);
void game_read_forget(void);
/* The watch (watch.c, measuring only: OPENDMT3_WATCH names a file, OPENDMT3_WATCH_ITEMS the values): once, then at each
 * of the game's presents a row of the values for the frame just made. */
void watch_attach(void);
void watch_frame(long frame);
/* Another chart for the score to load (chart.c, measuring only: OPENDMT3_CHART names it, OPENDMT3_CHART_SKIP the
 * loads before it that go as the game asks, 1 unless given): once the device is made, the score player's load
 * followed when it is where it was measured; each load said in the log. */
void chart_attach(void);
/* The smooth line (smooth.c, on its own where the native rate does not run): smooth_attach once the device is made
 * (`ex` for a Direct3D 9Ex device) follows the game's frames and the line's draw when the client is the one measured;
 * each of the game's frames is recorded from smooth_frame_start (its present's end) to smooth_frame_end (the next
 * present's start); smooth_reset lets the record go before a reset of the device; smooth_summary says the recorder's
 * counts (with the chain's two-second line). */
void smooth_attach(struct IDirect3DDevice9 *dev, int ex);
int smooth_on(void);
void smooth_frame_end(struct IDirect3DDevice9 *dev);
void smooth_frame_start(struct IDirect3DDevice9 *dev);
void smooth_reset(void);
void smooth_summary(void);
/* A sub-frame: smooth_ready when the last frame can be drawn again (recorded whole, a score playing in it);
 * smooth_move the line's move at the counter's reading `at` from where the frame drew it (the game's pixels), as
 * much further on the score as `at` is after the frame's own present;
 * smooth_draw draws the frame again in its target with the line there (its state from the frame's start, the game's
 * left as at its present after); smooth_counted counts sub-frames shown and those with no room, with a sub-frame's
 * time of late (ms). */
int smooth_ready(void);
double smooth_move(LONGLONG at);
/* When the game's own frame was presented (the counter): the sub-frames' timeline starts there. */
void smooth_presented(LONGLONG at);
int smooth_draw(struct IDirect3DDevice9 *dev, LONGLONG at);
/* The same with the line moved by `dx` of the game's pixels (0: unmoved, the self-check's). */
int smooth_redraw(struct IDirect3DDevice9 *dev, double dx);
/* The smooth line's self-check (post.c, measuring: OPENDMT3_SMOOTH_CHECK): the chain's picture in the back buffer
 * taken into memory, slot 0 the frame's own and slot 1 its redraw's; compared, the most a shown channel differs (-1:
 * nothing to compare), the first pixel at it in *at and the size in *w, *h. */
int post_check_take(struct IDirect3DDevice9 *dev, int slot);
/* Measuring (the smooth line's strip): post_copy_shown copies the picture the chain left in the back buffer into a
 * render target of its own on the card (NULL when it cannot; the caller lets it go), post_write_copy reads such a copy
 * back and writes it as a BMP at `path`. */
struct IDirect3DSurface9 *post_copy_shown(struct IDirect3DDevice9 *dev);
int post_write_copy(struct IDirect3DDevice9 *dev, struct IDirect3DSurface9 *copy, const char *path);
int post_check_compare(long *at, int *w, int *h);
void smooth_counted(int shown, int no_room, double late_ms);
/* Measuring (OPENDMT3_SMOOTH_WATCH=FILE): smooth_watching when on; each frame's pictures between smooth_watch_begin
 * and smooth_watch_end, a sub-frame's GPU work between its two smooth_watch_stamp (0 before, 1 after), and a row for
 * each picture presented (k 0 the game's own) with its times by the counter. */
int smooth_watching(void);
void smooth_watch_begin(void);
void smooth_watch_stamp(int k, int end);
void smooth_watch_row(long frame, int k, LONGLONG due, LONGLONG start, LONGLONG drawn, LONGLONG presented);
void smooth_watch_end(void);
/* The game's score watched (line.c, measuring only: OPENDMT3_LINE_WATCH names a file): once the device is made, the
 * score player's update followed (score.c) when it is where it was measured; at each of the game's presents, before
 * anything of the present's own, a row of the frame (its number) into the file. */
void line_attach(struct IDirect3DDevice9 *dev);
void line_present(long frame);

/* The game's sound, watched when OPENDMT3_SOUND_WATCH is set (sound.c): its DirectSound object as made, each frame's
 * cursor reading, and the counts into the log every two seconds. */
void sound_attach(void *direct_sound);
void sound_frame(void);
/* The music's and the key sounds' volumes (percent): where setting.ini started the game (once, before its buffers),
 * then the player's as they change; the game's buffers move by the difference (logic.c volume_moved). */
void sound_volumes_start(int music, int keys);
void sound_volumes(int music, int keys);
/* The last stage of the game's sound (mix.c): its audio clients' tables turned to ours before the game opens its sound,
 * the master volume and the equaliser it puts on the mix (set from the game's thread), and its log lines each frame. */
void mix_install(void);
void mix_set(const SoundValues *v);
void mix_frame(void);
/* The sound's values (soundset.c): read from the launcher's start and kept in the file the launcher writes too; each
 * frame another writer's change is taken; the in-game panel changes one; the version moves with every change. */
void soundset_start(void);
void soundset_frame(void);
const SoundValues *soundset_values(void);
long soundset_version(void);
void soundset_change(int which, int value);
/* What waits to be written into the sound file, written now (the game's quit), a second at most: 1 when nothing waits
 * after it. */
int soundset_flush(void);
/* The sound file at `path` with the values in `mask` set from `v` and every other line of `old` (the file as read under
 * its lock) kept, swapped in whole through a temporary beside it: 1 when written, else 0 with Windows' error. */
int soundset_write_file(const WCHAR *path, const char *old, const SoundValues *v, unsigned mask, DWORD *error);
/* The equaliser's bands a live stream leaves off at its sample rate (bit b: the band's middle at or above half the
 * rate): the in-game panel shows them off. */
unsigned mix_bands_off(void);
/* The game ending (the player chose Quit the game): from now the last stage fades the mix out over QUIET_MS and keeps it
 * silent to the end, whatever the game's code still plays. */
void mix_quiet(void);
void sound_summary(void);
/* The song's music as it plays (the music lock): how far it is in ms and the frame it started at; 0 when none plays. */
int sound_music_position(double *ms, long *started_frame);
/* Its place in its own sound (ms) and which play it is; 0 when none plays or it has played out. sound_song_move moves
 * that place by `ms` (0: not possible there). */
int sound_song_place(double *ms, long *start);
int sound_song_move(double ms);
/* Windows' shared sound engine at the shortest period the game's output offers, while the game runs (engine.c): after
 * the game's DirectSound object opened its device (`chosen`: the launcher's device's 16 GUID bytes; NULL: Windows'
 * default output), once a process, on a thread of its own; the log and openDMT3-sound.txt beside the DLL say what it
 * found. Nothing is asked when the launcher's Low latency is off. */
void engine_start(const uint8_t *chosen);
/* One line of the launcher's note of the run's sound (openDMT3-sound.txt beside the DLL: the mixer's, then the engine's
 * period's): `first` starts the note again, the others are added to it. */
void sound_note(const char *line, int first);
/* The launcher's Mixer through OpenAL Soft (openal.c): DSOAL's DirectSound object on `device` (NULL: Windows' default
 * output), in WASAPI's exclusive mode or its shared one; NULL when any step fails (the log says which, *failed names it
 * for the launcher's note and *hr holds its error), and the caller then opens Windows' own DirectSound. */
void *openal_create(const GUID *device, int exclusive, const char **failed, unsigned long *hr);
/* Frames presented since the game started (the game's own timers count them). */
long ingame_frame(void);

/* The game's window is known (from its Direct3D device): the layer takes its mouse and keys. */
void layer_attach(HWND game);
/* True while the menu or the question is up (the keyboard hook asks: the game then sees no key). */
int layer_holds_input(void);
/* The game's window, once the layer has it (NULL before). */
HWND layer_window(void);
/* The chip's numbers (OPENDMT3_FPS=on, the menu's Show FPS), twice a second from the device's present: `game`, the
 * game's frames a second, and `shown`, the pictures shown a second when more are shown than the game makes (the smooth
 * line's sub-frames), 0 otherwise. The chip shows them and the frame's mean length (the chain's own time is the log's,
 * never the screen's). */
void layer_fps(double game, double shown);
/* The game's first screen is showing (the chain saw a frame with something on it): the chip and the mark may show
 * from now on, and the bar shows by itself for a few seconds so the player sees where it is. */
void layer_first_screen(void);
/* The safety net stepped the chain down to this choice (aa_changed: the anti-aliasing was the step) to keep `fps`
 * frames a second (the rate its frames ran at): a toast on the game's screen for a few seconds, the log, and a line for
 * the launcher in openDMT3-picture.txt beside the DLL. */
void layer_stepped_down(int upscale, int aa, int aa_changed, int fps);
/* The supersampling chosen (`was`) could not be made on this card: `aa` runs in its place (one line for the launcher's
 * log, as the safety net's steps have). */
void layer_not_made(int was, int aa);
/* The game's window got a press of the mouse's button (input latency, measured with OPENDMT3_LATENCY_WATCH). */
void ingame_press(void);
/* A toast with these words, hanging from the game's top edge for a few seconds (from the bar's foot while the bar is
 * down); during a song it waits for the song's end, so nothing covers the game's groove meter while it is played. */
void layer_toast(const char *words);

/* The kinds of the layer's parts, for their costs and for the glass: the frame rate chip (its glass still, no live
 * blur under it), the glass panels over a live blur of the game (the bar, its chips, the menu or the question, the
 * toast), and the mark at the top centre (no glass). The chip and the mark are no panels: frames with them are judged
 * by the safety net, and they need no live blur. */
enum { PART_FPS, PART_BAR, PART_BAR_CHIPS, PART_PANEL, PART_TOAST, PART_MARK, PART_RESUME, PART_KINDS };
/* Whether a kind is a glass panel over a live blur. */
#define PART_IS_PANEL(kind) ((kind) != PART_FPS && (kind) != PART_MARK)
/* One part of the layer to draw this frame: its pictures (look.h), which change version whenever they are drawn
 * again (they are uploaded again then), where its sprite's top left goes on the target, its opacity now and its
 * kind. */
typedef struct {
    const Sprite *sprite;
    unsigned version;
    int x, y;
    float alpha;
    int kind;
    /* The mask's own version when it changes apart from the picture (the chip's glass is drawn once for a size, its
     * words twice a second): its mask is uploaded again only then. 0: with the picture. */
    unsigned mask_version;
    /* From layer_warm_parts only: the largest its pictures get at this size, in pixels (the panel's the question with
     * its line and the menu, the toast's the widest note; 0: as they are now). Its textures are made that large once,
     * so none is made while the game plays. */
    int room_w, room_h;
} LayerPart;
/* The layer's costs by kind of part since they were last read (post_layer_costs): the frames each kind was drawn in
 * and the CPU ticks of its uploads and draw calls there; its pictures uploaded again and their ticks; with the
 * diagnostic switch OPENDMT3_LAYER_TIMING=on (`timing`), its GPU time read four frames late, and the blur passes'. */
typedef struct {
    long frames[PART_KINDS];
    long long cpu[PART_KINDS];
    long uploads[PART_KINDS];
    long long upload_ticks[PART_KINDS];
    long gpu_n[PART_KINDS];
    double gpu_us[PART_KINDS];
    /* Measuring alone (OPENDMT3_LAYER_TIMING=sync), every other frame each part is drawn nine times over (eight copies
     * too faint to change a pixel): what nine cost against one is what one more draw adds, without the cost of making
     * the device idle around it. */
    long gpu9_n[PART_KINDS];
    double gpu9_us[PART_KINDS];
    /* Measuring alone: making the device idle with nothing to wait for, which "one draw alone" pays too (what a draw
     * alone costs past it is the part's whole cost a frame, its state changes and first draw included). */
    long idle_n;
    double idle_us;
    /* OPENDMT3_LAYER_TIMING=frame (measuring only): the chain's and the layer's whole work in a frame, the device made
     * idle before it and after it (nothing between): a phase with a part shown against one with none tells the part's
     * whole cost a frame as it is drawn. */
    long frame_n;
    double frame_us;
    long blur_passes;
    /* The glass parts composed into their own textures (post.c compose_part): a new blurred frame, picture or place. */
    long composed;
    long blur_gpu_n, blur_gpu9_n;
    double blur_gpu_us, blur_gpu9_us;
    int timing;
} LayerCosts;
/* Hand over the costs counted since the last call and start counting again (post.c). */
void post_layer_costs(LayerCosts *out);
/* The most parts in a frame (the chip, the mark, the bar and its chips, a panel, the toast), and the layer's sprites,
 * each with its own textures. */
#define LAYER_PARTS 8
/* The parts to draw this frame on a target of w x h pixels (the window's client area as the chain draws it, or the
 * game's own back buffer without the chain), in the order they are drawn; how many. Their motion (slides and fades)
 * is worked out here, once a frame. */
int layer_parts(LayerPart *out, int max, int w, int h);
/* Every picture the layer has, with the room each may take, at an opacity too small to show: post.c makes their
 * textures and draws them once when the layer first draws at a size, ahead of need. */
int layer_warm_parts(LayerPart *out, int max, int w, int h);
/* The CPU time the layer spent drawing its pictures again since the last call, by kind: how many times, the ticks in
 * all and the longest; and how many times GDI drew words for the chip's updates (none once its pieces are made). The
 * counts start again from zero after each call. */
void layer_redraws(long count[PART_KINDS], long long ticks[PART_KINDS], long long longest[PART_KINDS], long *chip_gdi);
/* Whether the game is to be held still now: the menu or the question is open while a song plays. */
int layer_hold_wanted(void);
/* While the game is held: every waiting message handled (the game's own window procedure is left out, its timers
 * wait); 0 when the hold must end at once (quitting, or the program's quit message, which is posted again). */
int layer_pump(void);
/* The game held still (1) or going on again (0): the layer's window procedure then keeps every message from the
 * game's own. */
void layer_holding(int on);
/* The player chose Quit the game. */
int layer_quitting(void);
/* The game is held still now (its frame does not change). */
int layer_is_holding(void);

/* The layer's drawing without the chain (post.c): its parts into the game's own back buffer, with no glass blur. */
void post_layer_without_chain(struct IDirect3DDevice9 *dev);
/* Its objects released before the game's reset (the fallback's state block). */
void post_layer_before_reset(void);

/* Holding the game's sound still (sound.c): the buffers playing now faded out and stopped where they were; then
 * played again from there with a fade in (play 0: only let go, as when quitting). Whether a song's music plays. */
void sound_hold(void);
/* One frame of the hold's fade out (from each held frame's present): the buffers stopped at its end. */
void sound_hold_step(void);
void sound_resume(int play);
int sound_song_playing(void);

/* The keyboard hook's state between calls: the answer's keys still down after the card closed. */
extern int g_keys_waiting;

/* The touch screen (touch.c, its rules in contacts.c): what openDMT3's own multiDLL.dll hands the game in place of the
 * cabinet's touch frame program, once the game opened it. A pointer message of the game's window (WM_POINTERDOWN,
 * UPDATE, UP, CAPTURECHANGED), before the game's own window procedure gets it as before. */
void touch_pointer(HWND w, UINT msg, WPARAM wp, LPARAM lp);
/* The mouse's left button went down (1) or up (0) on the game's window: whether Windows made it from a finger or a
 * pen (the finger is a contact already, so that button is no point of its own). */
void touch_button(int down);
/* Whether the last press of the left button was made by Windows from a finger or a pen (touch_button's judgement). */
int touch_button_from_finger(void);
/* For the layer's handle: whether a pointer (a pointer message's id) is a finger or a pen, and a pointer message's
 * place in the window's client pixels (`press`: the message is a press, which may teach how Windows gives places). */
int touch_finger_or_pen(UINT32 id);
POINT touch_client_point(HWND w, LPARAM l, int press);
/* The game's own view of its keys this frame, the overlay's hold applied: the mouse's left button, its one point. */
void touch_keys(const BYTE *keys);
/* The overlay took Windows' first finger (drawn down for the bar: `every` 0) or every contact down now (its menu or
 * question opened or closed: 1): none of them reaches the game again until it is lifted. */
void touch_withhold(int every);
/* The game's window lost its input (another program came forward): nothing on the screen any more. */
void touch_clear(void);
/* At each frame's start (measuring only, OPENDMT3_TOUCH_WATCH=on): what the game holds after its last read. */
void touch_frame(void);
/* Whether a press at client pixel (cx, cy) is the overlay's (layer.c): on the bar or a chip while the bar shows, on
 * the menu or the question, or anywhere while either is up. */
int layer_takes_press(int cx, int cy);
/* A finger other than Windows' first pressed the game (`pressed` 1) or let go of it (0, `any_down` whether one is still
 * down): play, as a click is (the bar goes, and no rest brings it for a while). */
void layer_finger(int pressed, int any_down);

#endif
