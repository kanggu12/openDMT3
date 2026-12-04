/*
 * The in-game layer's decisions, in plain C with no Windows calls, so the native tests run every one of them:
 * the launcher's settings as the DLL reads them, the frame clock, which keys the game may see, the menu and
 * the question (their rows, the keys that move between them), and where everything goes on the game's screen.
 */
#ifndef OPENDMT3_LOGIC_H
#define OPENDMT3_LOGIC_H

#include <stdint.h>

#include "postmath.h"

/* ------------------------------------------------------------------------------------------------- settings */

/* The launcher's variables the DLL reads at the game's start (values.py layer_environment makes each; a test there
 * checks every one it makes is in this list). */
extern const char *const SETTINGS_NAMES[];
extern const int SETTINGS_COUNT;

/* What the launcher asked for, read from its environment variables at the game's start (layer_settings). */
typedef struct {
    int korean;            /* OPENDMT3_LANGUAGE=ko: the layer's words in Korean */
    int cursor;            /* OPENDMT3_CURSOR=off: the game's pointer left to the game (a touch screen hides it) */
    int even_pacing;       /* OPENDMT3_PACING=even or music: openDMT3's clock holds 60.0 a second, not the client's own steps */
    int music_lock;        /* OPENDMT3_PACING=music: while a song's music plays, its clock leads (frame k at k/60 s of it) */
    int show_fps;          /* OPENDMT3_FPS=on: the frame rate chip over the game */
    int fps_corner;        /* OPENDMT3_FPS_POSITION: the chip's corner (CORNER_*; the bottom right unless chosen) */
    int has_device;        /* a sound device was chosen (not Windows' default) */
    uint8_t device[16];    /* its GUID, in the byte order of Windows' GUID structure */
    int upscale;           /* OPENDMT3_UPSCALE: off, smooth, fsr1 or nis (postmath.h's UPSCALE_*) */
    int sharpness;         /* OPENDMT3_SHARPNESS: 0 to 100, for FSR 1's RCAS and NIS's sharpening */
    int antialiasing;      /* OPENDMT3_ANTIALIASING: postmath.h's AA_* */
    int fill;              /* OPENDMT3_PICTURE_SHAPE=fill: the picture stretched to the window; keep (the default): its
                            * own 5:3 shape, bars on the other two sides */
    int pass_times;        /* OPENDMT3_PASS_TIMES=on: the picture's GPU time by pass measured (Screen page, Measure the
                            * picture's GPU time; off by default) */
    int low_latency;       /* OPENDMT3_LOW_LATENCY=off: Windows' sound engine left at its own period; on by default,
                            * the shortest one the game's output offers asked for while the game runs (engine.c) */
    int sound_path;        /* OPENDMT3_SOUND_PATH: SOUND_PATH_* below (Windows' DirectSound unless chosen) */
    Tone tone;             /* OPENDMT3_BRIGHTNESS, OPENDMT3_CONTRAST, OPENDMT3_SATURATION, OPENDMT3_GAMMA: the picture's
                            * tone (postmath.h), 0 each by default */
    int textures_2x;       /* OPENDMT3_TEXTURES=2x: the game's own pictures enlarged twice on the card (textures.c) */
    int bars;              /* OPENDMT3_BARS: postmath.h's BARS_*, what is beside a picture that keeps its shape */
    int render_display;    /* OPENDMT3_RENDER=display (or a supersampled anti-aliasing, which needs it): the game drawn at
                            * the picture's size in the window (render.c), not at its own 1280x768 enlarged after (game,
                            * the default) */
    int audio_offset;      /* OPENDMT3_AUDIO_OFFSET: milliseconds a song's notes and their judging are held behind its
                            * music, for a sound device that plays late (Sound page, Audio offset; 0 to
                            * AUDIO_OFFSET_MAX, 0 by default): score.c, with any pacing */
    int motion;            /* OPENDMT3_MOTION_CLARITY: MOTION_* (Screen page, Motion; off by default) */
    int flip;              /* OPENDMT3_FLIP_MODEL=on: Direct3D 9Ex's flip model for the borderless window (Screen page,
                            * Advanced, Flip model; off by default) */
} Settings;
/* The Screen page's Motion clarity choices: off, a CRT's rolling beam and black frames (strobe.c: every row lit from
 * the frame's first refresh), by the launcher's names off, crt and bfi (values.py MOTION_CLARITIES). */
enum { MOTION_OFF = 0, MOTION_CRT = 1, MOTION_BFI = 2 };
/* The audio offset's most, ms: past the delays of Bluetooth and HDMI outputs (100 to 300 ms). The frames can always be
 * held back to a later music; none is offered the other way: on a 60 Hz display with VSync, frames cannot come sooner
 * than one a refresh, so frames ahead of the game's own start would never be reached. */
#define AUDIO_OFFSET_MAX 500

/* The way the game's DirectSound calls reach the device (openal.c), in the launcher's order: Windows' own DirectSound
 * (the default), or DSOAL's DirectSound over OpenAL Soft on WASAPI in shared mode or in exclusive mode. */
enum { SOUND_PATH_DIRECTSOUND = 0, SOUND_PATH_OPENAL = 1, SOUND_PATH_OPENAL_EXCLUSIVE = 2, SOUND_PATHS = 3 };
/* Their names (the launcher's, values.py SOUND_PATHS). */
extern const char *const SOUND_PATH_NAMES[SOUND_PATHS];

/* The game's own picture, and its frame rate: its logic runs once a frame, so it holds 60 a second (measured: its
 * timers count frames). */
#define GAME_W 1280
#define GAME_H 768
#define GAME_FPS 60

/* The frame rate chip's corners, in the launcher's order (values.py FPS_POSITIONS). The bottom right is the default:
 * measured on the game's screens, the chip there (one line under the notes' rings, in the corner the game's FREE PLAY
 * label held: freeplay.c leaves it out) covers none of the game's own labels, lines or buttons, where every corner's
 * very edge holds some. */
enum { CORNER_TOP_LEFT = 0, CORNER_TOP_RIGHT = 1, CORNER_BOTTOM_LEFT = 2, CORNER_BOTTOM_RIGHT = 3 };
/* A corner by the launcher's name for it (top_left, top_right, bottom_left, bottom_right, any case); -1 for none. */
int corner_from_name(const char *name);

/* The defaults: English, our pointer, the client's own frame steps, Windows' default sound device, no frame rate
 * chip (its corner the bottom right). */
void settings_default(Settings *s);
/* Read one value into the settings by the variable's name; an unknown or bad value leaves the default. */
void settings_read(Settings *s, const char *name, const char *value);
/* A GUID in Windows' text form ({xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx}, the braces optional) into 16 bytes, in the
 * order of Windows' GUID structure (Data1-3 little-endian); 1 when it is one. */
int parse_guid(const char *text, uint8_t out[16]);
/* The 16 bytes back to Windows' text form, in upper case with braces (39 bytes with the end). */
void format_guid(const uint8_t in[16], char out[39]);

/* --------------------------------------------------------------------------------------------- frame clock */

/* The frame clock, in ticks of a counter (QueryPerformanceCounter): when the next frame is due. */
typedef struct {
    int64_t period;        /* ticks a frame */
    int64_t next;          /* when the next frame may go out (0: no frame yet) */
} Pacer;

/* A pacer for `fps` frames a second on a counter of `frequency` ticks a second (fps 0: none). The pacer's next tick
 * may be moved by the music lock and the display lock below before pacer_wait reads it. */
void pacer_start(Pacer *p, int64_t frequency, int fps);
/* The pacer at another rate from its next frame on (the native rate's switch between a song and the rest): its next
 * tick kept, so the frame now due goes on its time and the one after it a new period later (the carry starts again). */
void pacer_rate(Pacer *p, int64_t frequency, int fps);
/* The same with the period given in the counter's ticks (a display's exact rate: 119.88 Hz is 83 416 ticks of a 10 MHz
 * counter, where 119 would be 84 033); 0 or less leaves none. */
void pacer_period(Pacer *p, int64_t period);
/* The counter's ticks a frame at `rate` frames a second, cut as pacer_rate's whole division is (a whole rate's period
 * the one it always had; 0 for no rate or counter). */
int64_t rate_period(int64_t frequency, double rate);
/* Measuring only (OPENDMT3_PRESENT_EVERY=N): whether the game's frame `frame` (counted from 1) is handed to the
 * display when only every Nth is: `every` 1 (or unset, below 0) every frame as ever, 0 none, N the Nth, the 2Nth
 * and on. A frame not handed over is made, waited for and timed as ever: what the frames cost without the display's
 * own path (under Wine each frame shown is copied to the virtual screen, on the GPU read back from the card). */
int present_handed(int every, long frame);
/* The display lock's refresh when the game's screen changes rate during a game (hooks.c follow_display), `ticks` the
 * new rate's period in the counter's ticks: a lock that runs (`*refresh` set) takes it; one kept aside while the display
 * follows the frames (`*kept` set, `*refresh` 0) stays aside at the new period, for when the display keeps its own
 * refresh again; one stopped since the raster did not move (both 0) stays stopped. Returns the period motion clarity's
 * sub-frames go on at: the new one where the lock runs or is kept aside, 0 where it stopped (or no period given), the
 * sub-frames then as they were. */
int64_t refresh_follow(int64_t *refresh, int64_t *kept, int64_t ticks);
/* A display's exact rate: its mode's whole hertz (as Direct3D and Windows' modes give it: 119.88 Hz is 119, 59.94 is
 * 59), unless the signal on its cable (QueryDisplayConfig's rational rate) is within 1 Hz of it, which is then the
 * exact one (119.88, 143.98, 239.76); a signal further away (Windows 11's dynamic rate gives programs 60 while the cable
 * carries 120) leaves the mode's. 0 with no mode rate. */
double display_rate_exact(int mode_hz, double signal_hz);
/* Where in its refresh a display is at `now` (0 at its start, below 1), for one whose refreshes began at `origin` and
 * last `period_milli` thousandths of the counter's ticks each (the measuring runs' own display: OPENDMT3_VBLANK=wait on
 * a virtual screen); whole numbers to the end, so hours on are as exact as the first second. -1 with no period. */
double refresh_phase_at(int64_t now, int64_t origin, int64_t period_milli);
/* At `now`, how many ticks to wait before this frame goes out (0: at once); the pacer moves on by one frame.
 * A frame late by more than one period starts the count again from now, so a long load never makes a burst. */
int64_t pacer_wait(Pacer *p, int64_t now);

/* Locked to the music: the game's notes move once a frame, so frame k of a song belongs at k/60 s of its music. Each
 * frame, how far the music is ahead of the frames (ms; positive: the frames are behind, as after a stall) moves the
 * next tick: smoothed over frames (the sound card's cursor moves in steps), nothing within 1 ms, at most 1 ms a
 * frame for a small drift and 4 ms a frame to win back a stall, so a correction is spread over many frames and never
 * skips or doubles one. */
typedef struct {
    double smooth;         /* the smoothed distance, ms */
    int primed;            /* a first reading taken */
} MusicLock;
void music_lock_start(MusicLock *m);
/* The ticks to take off the next frame's tick (negative: to add), for a frame of `period` ticks. */
int64_t music_lock_step(MusicLock *m, double ahead_ms, int64_t period);
/* The same at `fps` frames a second (the native rate): the step is already a share of a 60 a second frame's (its ms
 * become ticks by the period, so the 1 and 4 ms limits a frame are 60/fps ms of ticks, the same a second), and the
 * readings are smoothed by the share that weighs them as a tenth a 60th of a second does (1 - 0.9^(60/fps)). */
int64_t music_lock_step_at(MusicLock *m, double ahead_ms, int64_t period, int fps);
/* The most the lock's next step may take off a tick, in ms: 4 while it wins back a stall (or before its first reading,
 * which may be one), 1 otherwise (the frame started just in time keeps that much spare for it). */
double music_lock_most(const MusicLock *m);

/* The music lock over a game's songs (hooks.c lock_to_music): the song locked (its music's start frame), the distance
 * the game itself started that music at against its frames, kept for the whole song, and the lock's readings. Through a
 * reset of the device or a frame with no reading, the same song goes on from its own start: a reset's stall is won back
 * as any stall is. A song with another start frame takes its own. */
typedef struct {
    long song;             /* the locked song's music start frame (-1: none yet) */
    double base;           /* that song's first distance, ms (the game's own start, kept) */
    int fresh;             /* the lock's readings start again at the song's next frame (after a reset or a gap) */
    int playing;           /* a song was read at the last frame (its lock moved that frame's tick) */
    MusicLock lock;        /* the readings, smoothed */
    int fps;               /* the frames a second its frames run at (0: GAME_FPS), for music_lock_step_at */
} SongLock;
void song_lock_start(SongLock *s);
/* A reset of the device, or a frame with no song to read: the lock's readings start again at the next song frame,
 * the song and its start kept. */
void song_lock_pause(SongLock *s);
/* A song frame: the song's music started at frame `started` and is `ahead` ms ahead of this frame at its tick. The
 * ticks to take off the next tick (negative: to add); *began set when this frame began the lock of a song, *off the
 * distance from the lock's target, ms. The frames stay with the music: the audio offset holds the chart back
 * (ChartLag), never the frames, which do not move it (the chart runs on the system's interrupt time). */
int64_t song_lock_frame(SongLock *s, long started, double ahead, int64_t period, int *began, double *off);

/* The audio offset's lag of a song's chart (score.c): the score player counts its ticks on its clock as ever, so its
 * own sounds (its background tracks, the music's start) go with the music, and what it shows and judges is that count
 * less a lag, so the notes and the presses judged against them meet the music where a sound device that plays late
 * lets it be heard. The lag is the offset in the song's ticks. From a score's start it grows by a quarter of each
 * frame's ticks until it is there (the shown tick moving at three quarters of the score's pace meanwhile: 0.32 s for
 * 80 ms, 2 s for 500), never past the count (the shown tick never below 0) and never taking the shown tick back; a
 * smaller lag (a slower tempo, fewer ticks for the same milliseconds) is taken at once, the shown tick going that
 * much further that frame. */
typedef struct {
    int primed;            /* a frame seen since the score's start */
    uint32_t real;         /* the score's own count at that frame */
    uint32_t shown;        /* the count shown and judged at that frame */
    uint32_t quarters;     /* the lag, in quarters of a tick */
} ChartLag;
void chart_lag_start(ChartLag *c);
/* The offset `offset_ms` in whole ticks of `ms_per_tick` ms (the nearest; 0 for no offset or a tempo not read). */
uint32_t chart_lag_ticks(int offset_ms, double ms_per_tick);
/* A frame of the score: its own count `real` and the lag's ticks `target` now; the count to show and judge. A count
 * gone back from the last frame's (set back by the game) starts the lag again at none. */
uint32_t chart_lag_frame(ChartLag *c, uint32_t real, uint32_t target);
/* The count shown at the score's own count `real` (not in whole ticks, at or past the last frame's) with the lag `c`
 * left as it is: the lag grown by a quarter of the ticks since the last frame up to `target`'s, as chart_lag_frame
 * would grow it, not in whole ticks either (the smooth line's place between two frames). */
double chart_lag_peek(const ChartLag *c, double real, uint32_t target);

/* The time a frame counts its chart at (clock.c), in ticks of the performance counter: the time the frame is due on the
 * frame clock, less what its count comes before that on the whole, so frames due an even time apart count an even time,
 * however much sooner or later each one's update runs. Never over CHART_CLOCK_MOST ms from the time now: a frame that
 * starts that much otherwise (at once where the ones before waited, after a load) counts the time now, as the client
 * does, and the lead is taken from it. */
#define CHART_CLOCK_MOST 3
typedef struct {
    int on;                /* frames on the clock are under way */
    int64_t lead;          /* how long before its due time a frame's count comes, on the whole */
    int64_t last;          /* the last frame's time: the next is never before it */
} ChartClock;
/* The time for a count made at `now` in a frame due at `due` (0: a frame on no clock of ours), `freq` ticks a second. */
int64_t chart_clock_frame(ChartClock *c, int64_t now, int64_t due, int64_t freq);

/* The chart kept with its song's music (clock.c, with the pacing locked to the music). The chart runs on the system's
 * clock and the music on the sound device's: the two are started together and then left to themselves, so a moment the
 * sound could not be played in (the PC busy, a device that stopped for an instant) left the notes ahead of their music
 * for the rest of the song, and a hold came back a step of the play cursor off. Each frame, the chart's time less the
 * music's place is set against what it was as the song started (the mean of its first CHART_MUSIC_START ms, past the
 * first moments of the device's own start): what it is off by, smoothed over a second (the play cursor goes in steps of
 * the device's), is won back by the chart's time going a hundredth faster or slower at most, which neither the eye nor a
 * hand can tell. Off by more than CHART_MUSIC_FAR ms, and by no more as time goes on, for a quarter of a second, it is
 * the music that is set where the chart is (*seek, the milliseconds to move its place by), a few times a song at most:
 * past them, or where that is not possible (chart_music_gave_up), the distance is kept as it is. */
#define CHART_MUSIC_SKIP 120
#define CHART_MUSIC_START 400
#define CHART_MUSIC_FAR 40
#define CHART_MUSIC_SEEKS 8
typedef struct {
    int on;                /* a song's music is being followed */
    long song;             /* which (its start) */
    double before;         /* the frames' time, ms, since it started, or since its place was last set */
    double sum, weight;    /* the first readings */
    int64_t base;          /* the chart's time less the music's place, kept (100 ns units) */
    int based;             /* known */
    double off;            /* how far the chart is ahead of the music against it, smoothed, ms */
    double away_first;     /* the readings far off in a row: the first, */
    double away_sum, away; /* their sum by time, and the time, ms */
    int seeks;             /* how often the music was set */
} ChartMusic;
void chart_music_stop(ChartMusic *c);
/* A count at the chart's time `at` (100 ns units, what this frame was shifted by before among it) `ms` after the last,
 * with music `song` at `place` ms at that time: what to add to the chart's time from this count on (100 ns units). */
int64_t chart_music_frame(ChartMusic *c, long song, int64_t at, double ms, double place, double *seek);
/* The music was set where the chart is, or could not be: then the distance is kept as it is. */
void chart_music_moved(ChartMusic *c);
void chart_music_gave_up(ChartMusic *c);
/* Once its start is known (based): the distance to keep is `base` (100 ns units) instead, what it is off by now won back
 * as anything else. */
void chart_music_keep(ChartMusic *c, int64_t base);
/* How far behind its note a song's music begins to sound (ms), over the songs so far: `behind` this song's, what they come
 * to on the whole returned. The mean of the last ones near their middle: a song whose sound stood still at its start says
 * nothing of the others. */
#define CHART_USUAL_SONGS 15
#define CHART_USUAL_NEAR 15.0
typedef struct {
    double behind[CHART_USUAL_SONGS];
    int n;
} ChartUsual;
double chart_usual(ChartUsual *u, double behind);

/* The presses' milliseconds after their notes (press.c, OPENDMT3_PRESS_LATE, measuring only): whole numbers from 0 to
 * PRESS_LATE_MAX split by commas, taken by the notes in turn, at most `most` of them into `ms`. The number read, or 0
 * when anything in the text is not such a number (no presses then). */
#define PRESS_LATE_MAX 1000
int press_values(const char *text, int *ms, int most);

/* The performance counter's readings as numbers to compute with on the game's thread, where Direct3D leaves the x87
 * computing in single precision (no D3DCREATE_FPU_PRESERVE): a reading (some 4e12 after days of a PC's uptime) taken
 * as a float is known only to tens of milliseconds, so readings stay whole numbers and only their small differences
 * become floats. counter_units: `ticks` of a counter of `freq` a second in 100 ns units (the interrupt time's), in
 * whole numbers; counter_ms_since: the milliseconds from `base` to `ticks`, from their whole difference. */
int64_t counter_units(int64_t ticks, int64_t freq);
double counter_ms_since(int64_t ticks, int64_t base, int64_t freq);

/* Two pictures of `w` x `h` pixels of four bytes each (blue, green, red and a fourth the screen never shows, as
 * X8R8G8B8 and A8R8G8B8 lie in memory), rows `pitch_a` and `pitch_b` bytes apart: the most any of the three shown
 * channels differs between them (0: the same picture), and in *at (when not NULL) the first pixel that differs by it
 * (y * w + x; -1 when none differs). The smooth line's self-check (smooth.c). */
int picture_difference(const uint8_t *a, int pitch_a, const uint8_t *b, int pitch_b, int w, int h, long *at);

/* Locked to the display (VSync on): the pacer's ticks kept in the middle of a refresh, so each frame's present
 * waits for the same refresh every time (on a 240 Hz display, every fourth) and a tick never wavers either side of
 * one. `phase` is where in its refresh the tick fell (0 the start of the refresh, 1 its end; negative: not known);
 * returns the ticks to move the next tick by (at most a 64th of a refresh a frame). */
int64_t display_lock_step(double phase, int64_t refresh_ticks);

/* Catching up with the music on a display that takes no frame sooner than its refresh. With VSync on, a present waits
 * for the display's next refresh, so a display under CATCHUP_HZ (60 Hz, the usual one, 59 for 59.94, or slower) shows
 * a new frame at most a millisecond a frame sooner than the game's 60 a second: the music lock's step taken off a tick
 * never reaches the screen, and frames behind the music after a stall would stay behind for the rest of the song. On
 * such a display the lock takes nothing off a tick (it still holds frames back, which a later refresh shows), and a
 * frame is left unshown instead: the game runs it, its present is not made, and the next frame goes out on its tick,
 * a whole frame (16.7 ms) further into the song. A display from CATCHUP_HZ up (75, 120, 144, 240 Hz), or VSync off,
 * takes the lock's own steps: nothing is left unshown there. */
#define CATCHUP_HZ 64
/* Whether a display takes no frame sooner than its refresh: VSync on and a refresh rate (Hz, as Windows gives it;
 * 0: not known) above 0 and under CATCHUP_HZ. */
int catchup_display(int vsync, int hz);
/* The frames' distance behind the music (the lock's reading at each frame shown, ms past its target; positive: behind)
 * is read over the frames shown since the last frame left unshown: when the median of the last CATCHUP_READINGS is
 * more than a frame, the next frame is left unshown, so at most one frame in CATCHUP_SPACING (one left out, five
 * shown) and never two in a row; once that median is within a frame, the catch-up is over. A frame is left unshown
 * only when the next one's work, the GPU's too, can be done before the refresh the skipped frame would have been shown
 * at; a frame after a skip that goes out, or has its picture done, later than a sixteenth of a refresh before it may
 * have missed it (the frame before shown twice, nothing won): no frame is left unshown for CATCHUP_REST frames after
 * it, nor for the rest of the song after CATCHUP_LATE of them. */
#define CATCHUP_READINGS 5
#define CATCHUP_SPACING (CATCHUP_READINGS + 1)
#define CATCHUP_REST 300
#define CATCHUP_LATE 3
typedef struct {
    double read[CATCHUP_READINGS]; /* the readings since the last frame left unshown, ms behind the music */
    int n, at;             /* how many of them (the oldest replaced past CATCHUP_READINGS), and where the next goes */
    int rest;              /* frames shown before one may be left unshown again (after one too late) */
    int late_song;         /* frames after a skip too late this song */
    int running;           /* a catch-up runs: it began with a frame to leave unshown and is not within a frame yet */
    int skips, late, unfit;    /* in it: frames left unshown, frames after them too late, frames not left unshown after
                                * all (the next one would not have been ready before the refresh, or a panel came) */
    long frames;           /* in it: the game's frames since it began, shown and not */
    double from_ms, to_ms; /* how far behind the music it began, and is now (ms) */
    int done;              /* a catch-up just ended within a frame (its numbers above, for its line): the caller
                            * clears it */
} CatchUp;
/* A new song's catch-up, nothing read yet. */
void catchup_start(CatchUp *c);
/* One frame shown while a song's music leads: the lock's reading `behind_ms`, and whether a frame may be left
 * unshown now (`may`: a display that takes no frame sooner, its ticks kept to its refresh, no glass panel up). 1 when
 * the next frame is to be left unshown (the caller then calls catchup_skipped or catchup_unfit for it). */
int catchup_frame(CatchUp *c, double behind_ms, int may);
/* For the frame to be left unshown, at `now` (its present asked for), due at the frame clock's `tick`, with the
 * display's `phase` now (0 the start of its refresh, 1 its end; negative: not known), every time a counter's: when the
 * blank begins that ends the refresh it would have been shown in, the first after its tick (after now, when it came
 * past its tick). The phase runs over the visible lines only (the raster's line over the mode's height), so the rest
 * of a refresh is taken as CATCHUP_VISIBLE of what it says: the blank after the visible lines is a few hundredths of a
 * refresh at the usual timings (45 lines of 1125 at 1080p). With no phase known, the earliest the display lock leaves
 * it: three eighths of a refresh after the tick. */
#define CATCHUP_VISIBLE 0.95
int64_t catchup_deadline(int64_t now, int64_t tick, int64_t refresh, double phase);
/* The least the next frame takes from the skipped frame's present to its picture done on the GPU: its work on the
 * processor (`cpu`: the slowest of the recent frames', from the game's control back to the frame ready to present),
 * then the post-process chain's passes on the GPU (`chain`: the slowest of the recent frames' chain on the GPU, timed
 * by its timestamps; 0: not timed), which start only once the processor's part hands them over. The game's own GPU
 * work is not timed: a frame after a skip whose picture comes too late for its refresh says so (catchup_after). */
int64_t catchup_work(int64_t cpu, int64_t chain);
/* Whether the next frame, started at once at `now`, goes out with its picture done an eighth of a `refresh` before
 * that `deadline` at the latest: done by its `work` (catchup_work), and not before the skipped frame's `tick`, which it
 * takes over. It then takes the refresh the skipped frame would have had. */
int catchup_fits(int64_t now, int64_t tick, int64_t deadline, int64_t work, int64_t refresh);
/* A reset of the device in the song: the readings start again at the song's next frame shown, the catch-up running and
 * its numbers kept, and the song's frames too late with them (the song goes on from its own start, as the lock does). */
void catchup_pause(CatchUp *c);
/* The planned frame was left unshown. */
void catchup_skipped(CatchUp *c);
/* The planned frame was shown after all (its next would not have been ready, or a panel came): the readings start
 * again, so the next try is CATCHUP_SPACING frames on. */
void catchup_unfit(CatchUp *c);
/* The frame after a skip went out: `in_time` whether it left, its picture done on the GPU, a sixteenth of a refresh
 * before the deadline at least. */
void catchup_after(CatchUp *c, int in_time);

/* Starting each frame just in time: the game reads its input at the start of its frame (GetKeyboardState, as soon as a
 * present hands control back), so a frame that waits for its tick at its end shows input a whole period old. With this
 * clock, the wait moves to before the frame instead: after a present, the game's next frame is held until its tick less
 * the time its work takes on the processor (from the moment it gets control back to the frame ready to present, the
 * slowest 1 % of the last JIT_WINDOW frames), less a spare that grows when a frame misses its tick (its picture not
 * done on the GPU by then) and shrinks back slowly while frames are in time. Ticks themselves do not move: the frames
 * still leave at 60.0 a second on their ticks, locked to the music and kept to the display as before. The first
 * JIT_SETTLE frames (the game's loading) start at once, as without it, and so do JIT_REST frames after JIT_STREAK
 * frames started late in a row missed their tick with the spare at its most (a GPU slower than the spare can cover:
 * holding frames would only make them late). */
#define JIT_WINDOW 120
#define JIT_SETTLE 600
typedef struct {
    int64_t period;        /* ticks a frame (0: no clock, never early) */
    int64_t frequency;     /* the counter's ticks a second */
    int64_t work[JIT_WINDOW];  /* the last frames' work on the processor, ticks: from the game's control back to the
                                * frame ready to present (its draws handed over, the frame before done on the GPU) */
    int kept, at;          /* how many of them are kept, and where the next goes */
    int64_t spare;         /* ticks kept spare before the tick, beyond the work */
    int calm;              /* frames in a row in time since the spare last grew */
    int settle;            /* frames still started at once (the game's loading) */
    int streak;            /* frames started late in a row that missed their tick with the spare at its most */
    int rest;              /* frames still started at once after such a streak */
} JitClock;
/* The spare's least and most: 1 ms, and a quarter of a frame. A miss adds 1 ms; after JIT_CALM frames in a row in time
 * (5 s) it gives back a tenth of a millisecond a frame down to the least. */
#define JIT_SPARE_MS 1.0
#define JIT_CALM 300
/* Three misses in a row at the most spare: five seconds of frames started at once, then the clock tries again. */
#define JIT_STREAK 3
#define JIT_REST 300
void jit_start(JitClock *j, int64_t frequency, int fps);
/* One frame's work on the processor in ticks, and whether its picture was done before its tick (`in_time` 0: it was
 * not); `early` whether the frame was started late by this clock (a miss there grows the spare; a frame started at once
 * tells the work alone). */
void jit_frame(JitClock *j, int64_t work, int in_time, int early);
/* How long before the next tick the next frame should start, in ticks: its work, the spare, and `slack` (what may still
 * move the tick earlier before the frame leaves: the music lock's and the display lock's most); 0 when the next frame
 * should start at once (no clock, still loading, resting after a streak of misses, or no room in a period). */
int64_t jit_lead(const JitClock *j, int64_t slack);
/* The work the lead counts on, ticks: the slowest 1 % of the kept frames (the second slowest of 120). */
int64_t jit_work(const JitClock *j);

/* Motion clarity's refreshes a frame for a display's rate in Hz: N for a whole multiple N of 60 from 120 up, within
 * 1 Hz (Windows gives a rate of 119.88 or 239.76 Hz as 119 or 239), 0 for any other rate. */
int strobe_refreshes(int hz);

/* A screen's refresh rates as Windows reads them (the 0.4.0 list's #9): `current`, the rate programs are given now (the
 * display mode's); `highest`, the highest of its modes at its present size; `signal`, the rate the cable carries to the
 * monitor (QueryDisplayConfig's), which is above the current one where Windows 11's dynamic refresh rate shows programs
 * 60 Hz while the monitor runs faster. 0: not known. What motion clarity needs said of it: */
enum {
    REFRESH_AS_IS = 0,     /* nothing: the rate given is the highest (or nothing is known) */
    REFRESH_SET_LOWER,     /* the screen is set below its highest rate at this size (Windows' display settings) */
    REFRESH_DYNAMIC        /* dynamic refresh rate: the monitor runs faster than programs are given */
};
int refresh_advice(int current, int highest, int signal);
/* The rate motion clarity is offered from: the highest at the screen's size, else the current one (0: none known). */
int refresh_offered(int current, int highest);

/* The flip model's present statistics over two seconds, judged: whether the display follows the frames (a variable
 * refresh rate). `refreshes_a_frame` is what the display's mode gives a 60 a second frame (4 at 240 Hz); `steps` the
 * game's own frames that were the only present shown since the one before, `one_steps` those shown one refresh after
 * it. It follows when the mode gives two or more and nine in ten of at least 60 such frames took one. */
int display_follows(int refreshes_a_frame, long steps, long one_steps);

/* The post-process chain's safety net: a frame counts against the chain when it took longer than a frame of the rate
 * it ran at (60 a second, or the native rate's R in a song: 4.17 ms at 240 Hz) with 1 ms to spare, and would not have
 * without the chain's time, or the chain is GUARD_MUCH of it or more; two windows of a second's frames in a row
 * (GUARD_WINDOW at 60, R at R; or GUARD_WINDOW_MS of slower ones), each with half of them so, step the chain down. A frame at another rate
 * starts the windows again (a frame late for 240 Hz is none for 60). The game's first 10 s (its loading) are not counted,
 * nor the frames right after a step while its readings catch up. */
typedef struct {
    int seen, late;        /* frames counted in this window, and those late by the chain's doing */
    double window_ms;      /* their time */
    int bad;               /* windows in a row with half their frames late */
    int settle;            /* frames still not counted after a start or a step, and at most this long */
    double settle_ms;
    double rate;           /* the rate this window's frames ran at (0: none yet) */
    double chain_ms;       /* the chain's time a frame, smoothed */
} Guard;
#define GUARD_WINDOW 60
#define GUARD_NEED 30
#define GUARD_WINDOW_MS 2000.0
#define GUARD_FEW 12
#define GUARD_MUCH 0.4
#define GUARD_FIRST_MS 10000
void guard_start(Guard *g);
/* One frame's length, the chain's time for a recent frame (ms; negative: not known) and the rate the frame ran at
 * (frames a second; under 60, none given: 60). 1 when the chain should step down now (the window then starts again). */
int guard_frame(Guard *g, double frame_ms, double chain_ms, double rate);
/* guard_frame for a frame shown in `presents` presents: one shown over motion clarity's sub-frames (more than one) is
 * not judged, nor counted (the sub-frames' own wait leaves the game's next frame a refresh, which says nothing of the
 * chain's cost: a lighter picture would not give it more), but by the supersampling's part of the game's own drawing
 * (`drawn_ms`; 0: none, below 0: not known) when that is GUARD_MUCH of the frame or more. */
int guard_frame_shown(Guard *g, double frame_ms, double chain_ms, double drawn_ms, int presents, double rate);

/* ------------------------------------------------------------------------------------------- keys the game sees */

/* While the layer holds the input, the game's view of the keyboard and the mouse's buttons (GetKeyboardState's
 * 256 bytes) is changed in place: with the menu or the question up, nothing is down; after they close (or after a
 * press on the layer's buttons), the keys and the button that answered them stay up for the game until they are
 * really released, so the answer never reaches the game as a touch or a key. Esc never reaches the game: the game's
 * own Esc ends it at once with no question, a quit by a key as Alt+F4 would be, and only the bar's X quits. Returns
 * the new `waiting` value. */
int hold_keys(uint8_t keys[256], int card_open, int waiting);

/* ------------------------------------------------------------------------------------------ menu and question */

enum { CARD_NONE = 0, CARD_MENU = 1, CARD_QUIT = 2, CARD_SOUND = 3 };
/* What a key or a choice does. */
enum { ACT_NONE = 0, ACT_REDRAW = 1, ACT_CLOSE = 2, ACT_QUIT = 3, ACT_FPS = 4,
       ACT_SOUND_OPEN = 5,  /* the menu's Sound: the sound panel in its place */
       ACT_SOUND = 6,       /* the keys moved the focused value of the sound panel by c->step steps */
       ACT_SOUND_BACK = 7 }; /* the sound panel's way back (Esc, its title tab): the menu again, its ring on Sound */

typedef struct {
    int open;              /* CARD_NONE, CARD_MENU, CARD_QUIT or CARD_SOUND */
    int focus;             /* the row or answer the keyboard's ring is on */
    int korean;
    int fps;               /* whether the frame rate chip shows (the menu's Show FPS row says it and turns it) */
    int song;              /* a song plays: the question says what quitting loses only then (on the game's menus it
                            * would not be true) */
    int sound[8];          /* the sound panel's values as they are (SoundValues' order: master, music, keys, the five
                            * bands), copied in by the layer before it draws */
    int step;              /* the keys' last move of a sound value (ACT_SOUND): +1 or -1 steps */
    unsigned sound_off;    /* the equaliser's bands left off at the sound's sample rate (bit b: band b), shown off */
} Card;

/* How many answers the card has: the menu's four rows (Back to the game, Show FPS, Sound, Quit the game), the
 * question's two (Keep playing, Quit the game), the sound panel's eight columns (master, music, key sounds, then the
 * equaliser's five bands). */
int card_count(const Card *c);
/* The words of answer i, in the card's language (UTF-8, in capitals as the game writes its buttons); whether it is the
 * one that quits. */
const char *card_label(const Card *c, int i, int *danger);
/* The state a row shows at its right (Show FPS: ON or OFF; Sound: a › for the panel it opens), a sound column's value
 * over it (80, +3), or NULL. */
const char *card_state(const Card *c, int i);
/* The question's title and its one line (as the game writes its own: a sentence); NULL for the menu, which has
 * neither. The line is there only while a song plays (c->song): NULL on the game's menus. */
const char *card_title(const Card *c);
const char *card_line(const Card *c);
/* Open the menu or the question, the ring on the first answer (going on), so Enter at once keeps the game. */
void card_open(Card *c, int what);
/* A key while the card is open (Windows' virtual-key numbers): what it does. */
int card_key(Card *c, unsigned vk);
/* Answer i chosen (Enter or a click): what it does. The menu's Show FPS turns c->fps over and leaves the menu open
 * (ACT_FPS); the layer shows or hides the chip by it. */
int card_choose(Card *c, int i);
/* A sound value's step for the keys and the wheel: 5 % for a volume, 1 dB for a band. */
int sound_step(int which);

/* ------------------------------------------------------------------------------------------------- layout */

/* A box on the screen, in pixels. */
typedef struct {
    float x, y, w, h;
} Box;

/* Output pixels per game pixel for a game area this many pixels tall: the game draws 768 lines, so everything of the
 * layer keeps the game's own proportions and type sizes at every size of the window, as the game's own panels do
 * (Windows' scaling sizes the pointer, which Windows draws). In a window shorter than the game's picture the layer
 * shrinks with the game down to its smallest unit, where its chips are still a mouse's size; below that it keeps that
 * size. The smallest unit is UI_UNIT_MIN at 96 dpi and grows with Windows' scaling as the pointer does (ui_unit_floor:
 * at 150 % a 50 x 34 chip is 56 x 38 pixels at the least, the dart 48). */
#define UI_UNIT_MIN 0.75f
float ui_unit(int area_h);
/* The display's dots an inch, as Windows gives them to the game (the layer's, once it is attached): the smallest unit
 * from then on. */
void ui_unit_floor(int dpi);

/* Where the layer's parts go in a game area w x h (output pixels, (0, 0) its top left), with the menu or the question
 * open as the card says. Everything stays in the game's top band and at its right: nothing in the middle, where the
 * notes come (but for the sound panel's left end; a song is held while it is open). */
/* The bar's chips, left to right at its right end: the menu, then the window's own three as Windows orders them
 * (minimise, full screen or back to a window, the X), a little apart from the menu. */
enum { CHIP_MENU = 0, CHIP_MIN = 1, CHIP_FULL = 2, CHIP_X = 3, CHIPS = 4 };
typedef struct {
    float u;               /* output pixels per game pixel */
    Box bar;               /* the top bar: the game's whole width, as tall as the game's own top bar */
    float name_x, name_y;  /* the product's name: its left edge and its middle */
    float name_h;          /* the product's mark's height (the launcher's picture of it is drawn to this height) */
    Box chip[CHIPS];       /* the bar's chips at its right (CHIP_*), each the box its leaning plate fills */
    Box panel;             /* the menu or the question, hanging from the bar's foot under its chip (w 0: none open) */
    Box tab;               /* the question's title tab, hanging from the panel's top edge */
    float line_y;          /* the question's one line, its capitals' middle (with no line: none) */
    Box rows[8];           /* the menu's rows, the question's answers side by side, or the sound panel's columns */
    Box hit[8];            /* where a press is taken for each (the menu's rows reach over their gaps and sides, so a
                            * press anywhere in the menu is the nearest row's; the others as drawn) */
    Box track[8];          /* the sound panel's columns' tracks: a value's place, its highest at the top */
    Box back;              /* the sound panel's way back to the menu: its title tab and the room under it (w 0: none) */
    float sound_value_y, sound_name_y; /* the sound panel's columns' values' and names' middles (their capitals') */
    int count;
    float px_name, px_title, px_line, px_button, px_small;   /* type sizes, output pixels */
} UiLayout;
void ui_layout(const Card *c, int area_w, int area_h, UiLayout *out);

/* What a point of the game area is on while the bar shows: a chip (the menu's, minimise, full screen, the X), an
 * answer (0 to 3), the open panel elsewhere, the bar elsewhere, or nothing of the layer's. */
enum { HIT_NONE = -1, HIT_MENU = 100, HIT_X = 101, HIT_PANEL = 102, HIT_BAR = 103, HIT_MIN = 104, HIT_FULL = 105,
       HIT_BACK = 106 };
int ui_hit(const UiLayout *l, float x, float y);
/* The sound panel's value at height y on column i's track, and the height a value stands at on it. */
int ui_sound_value_at(const UiLayout *l, int i, float y);
float ui_sound_y(const UiLayout *l, int i, int value);
/* What a press at height y in sound column i is on: its track (with room for the knob at either end), which a tap or a
 * drag moves, or its value or name, which only choose the column (a tap on MUSIC never mutes it). */
enum { SOUND_ZONE_CHOOSE = 0, SOUND_ZONE_TRACK = 1 };
int ui_sound_zone(const UiLayout *l, int i, float y);
/* A tap on column i's track (pressed and let go without drawing): one step towards the tap, +1 above the knob's middle,
 * -1 below it (sound_step's size), 0 on it. */
int ui_sound_tap(const UiLayout *l, int i, int value, float y);
/* A press on the track drawn from `press_y` to `y`: whether it is a drag yet (drawn far enough that a finger's tap is
 * not one), and the value it sets: the value it had at the press moved by the drawn length on the track's scale (the
 * knob never jumps to where the finger landed), in the column's steps, within its range. */
int ui_sound_dragging(const UiLayout *l, float press_y, float y);
int ui_sound_drag(const UiLayout *l, int i, int value_at_press, float press_y, float y);
/* The wheel's travel over the sound panel: `delta` (WHEEL_DELTA, 120, a notch) added to what is left in *rest, the
 * whole notches it makes (each a step), the rest kept (a touchpad's small pieces add up to a step). */
int wheel_notches(int *rest, int delta);
/* Whether a press is the second of a double-click whose first opened the panel under it (the menu's Sound pressed
 * twice): within Windows' double-click time and rectangle of the press that opened it. Such a press changes nothing. */
int ui_repeat_press(double since_open_ms, float dx, float dy, double double_ms, float double_w, float double_h);

/* The way back into a song after the menu, the question or the sound panel closes while it is held (or the game comes
 * back from the taskbar): 3, 2, 1 for RESUME_MS in the game's popup, the song still held, then it goes on. The digit
 * shown at `since_ms` after the close, 0 once it is over. */
#define RESUME_MS 1500.0
int resume_digit(double since_ms);
/* The countdown's popup: in the middle of the game area (the song is held still under it, and it is gone before a note
 * moves), the game's message box's shape. */
Box resume_box(int area_w, int area_h);

/* What the bar says from the moment the player chose Quit the game until the game has ended, in the card's language
 * (UTF-8), where its chips were. */
const char *quit_words(int korean);
/* The chip a hit is on (CHIP_*), or -1 for any other hit. */
int ui_hit_chip(int hit);
/* ui_hit_moved for a press, with the bar `coming` down (wanted, not yet in place): where it is drawn counts first, then
 * a press on a chip's final place is that chip's (a slow game draws the bar there a frame or two after the player
 * aimed at it); while the bar goes up such a press is the game's. */
int ui_hit_settling(const UiLayout *l, float x, float y, float bar_dy, float panel_dy, int coming);
/* The chip whose place in the bar (where it stands when the bar is down) a point is on, or HIT_NONE: what a press the
 * game takes was aimed at, for the log (a press is never lost silently). */
int ui_press_aim(const UiLayout *l, float x, float y);

/* The pointer at the very top edge of the game area (the bar's own way in: the band where the game draws no note). */
int ui_at_top_edge(float y, int area_h);
/* A press that began at the top edge and is drawn down this far: a finger asking for the bar. */
int ui_swipe_down(float start_y, float y, int area_h);

/* The mark at the top centre that says where the bar is, the bar's handle (OpenDMTQ's word): a rail along the top edge
 * and a small tab in the game's own tab shape hanging from it, deeper while the pointer is on it (`lit`), within the
 * game's top 12 lines (the groove meter's chrome rim in a song). Its box is the rail's width and the tab's depth.
 * A press on it is the game's in a song; outside one, after the game's quiet, it is the overlay's (MarkPress). */
Box ui_mark_box(int area_w, int area_h, int lit);
/* Whether a point is on the mark, or near enough to rest there (its box and 10 game pixels round it). */
int ui_on_mark(float x, float y, int area_w, int area_h);

/* When the bar may come from a rest (the pointer at the top edge or on the mark): the pointer must have moved there
 * with no button down and stayed REVEAL_REST_MS, and the game must have had no press or release for REVEAL_QUIET_MS
 * (a click or a held note at the top of a song is play, never a wish for the bar). A press or a release takes the rest
 * back: the pointer must move there again. Times in milliseconds of any one clock. */
#define REVEAL_REST_MS 150.0
#define REVEAL_QUIET_MS 1500.0
typedef struct {
    double pressed_at;     /* the last press or release on the game (far in the past at the start) */
    int down;              /* a button is down on the game now */
    int armed;             /* the pointer came to rest at the top edge or on the mark by moving there */
    double rest_at;        /* when it came there */
} RevealGate;
void gate_start(RevealGate *g);
/* A press (`down` 1) or a release (0) of a mouse button on the game. */
void gate_press(RevealGate *g, double now, int down);
/* The pointer moved over the game: `at_place` whether it is at the top edge or on the mark now, `button_down` whether
 * a button is held. */
void gate_move(RevealGate *g, double now, int at_place, int button_down);
/* Whether the bar comes now from the rest (`still_there`: the pointer is at the place now); 1 takes the rest back. */
int gate_due(RevealGate *g, double now, int still_there);
/* No press or release for REVEAL_QUIET_MS and nothing down: a finger drawn down from the top edge brings the bar only
 * when its press came after such a quiet. */
int gate_quiet(const RevealGate *g, double now);
/* A pause longer than GATE_STALL_MS with no frame of the game's (a load, a hitch, the game held or minimised): the
 * presses made meanwhile reach the game only after it, so the pause is neither rest nor quiet. */
#define GATE_STALL_MS 250.0
/* The game drew no frame for `gap` ms before `now`: a press and a rest from before the pause move on by it, so each
 * stands as far back in the game's running time as it did. */
void gate_stall(RevealGate *g, double now, double gap);

/* A press on the mark, the bar's handle (a finger's tap or long press, or the mouse's click): the bar comes from it
 * when it is let go on the handle before MARK_HOLD_MS (a tap), when it stays on the handle MARK_HOLD_MS (a long press),
 * or when it is drawn down 24 game lines from where it began. The press is the overlay's (kept from the game until let
 * go) only while the mark shows, after the game's quiet (gate_quiet: a press at the top of a song's play is play) and
 * never while a song plays (a finger there is the game's, whatever it lands on). Slid off the handle, it changes its
 * mind: neither its release nor its time brings the bar (a draw down still does). */
#define MARK_HOLD_MS 500.0
typedef struct {
    int on;                /* a press on the handle is held, the overlay's */
    int fired;             /* it brought the bar already: nothing more until it is let go */
    int off;               /* it slid off the handle */
    double at;             /* when it began */
    float y0;              /* where it began, down the game area */
} MarkPress;
/* A press at (y) of the game area: `on_mark` on the handle while it shows, `quiet` the game's quiet, `song` a song's
 * music playing. 1 when the press is the overlay's. */
int mark_press_begin(MarkPress *m, double now, int on_mark, int quiet, int song, float y);
/* The press moved to (y), on the handle or not: 1 when it is drawn down far enough to bring the bar (once). */
int mark_press_move(MarkPress *m, int on_mark, float y, int area_h);
/* Each frame while it is held: 1 when it has stayed on the handle MARK_HOLD_MS (once). */
int mark_press_due(MarkPress *m, double now);
/* Let go, on the handle or not: 1 for a tap that brings the bar. The press is over either way. */
int mark_press_end(MarkPress *m, int on_mark);

/* How long the bar stays, as OpenDMTQ's bar: whole for BAR_STAY_MS after the pointer was last on it (or after a rest
 * brought it), then it slides back up into the top edge (the layer's slides, below); a finger's bar whole for
 * BAR_TOUCH_MS (a finger leaves no pointer on it); by itself (the game's first screen, a switch between a window and
 * full screen) whole for BAR_REVEAL_MS whatever the pointer does. Times in milliseconds of any one clock. */
#define BAR_STAY_MS 600.0
#define BAR_TOUCH_MS 4000.0
#define BAR_REVEAL_MS 3000.0
typedef struct {
    double since, stay;    /* whole until since + stay */
    double reveal_until;   /* and until this, by itself */
    int by_touch;          /* brought by a finger: the pointer Windows parks where it was is no mouse on the bar */
    int parked;            /* came by itself: a pointer left on its band before is no mouse on it until it moves */
} BarClock;
void bar_clock_start(BarClock *b);
/* A rest at the top edge or on the mark brought it, or the pointer is on it now: whole for BAR_STAY_MS from now (a
 * finger's bar keeps its own time). */
void bar_clock_rest(BarClock *b, double now);
/* A finger drawn down from the top edge brought it. */
void bar_clock_touch(BarClock *b, double now);
/* It shows by itself. */
void bar_clock_reveal(BarClock *b, double now);
/* A press on the game: it goes at once (sliding up). */
void bar_clock_hide(BarClock *b);
/* The mouse moved with its button up: the pointer is the mouse's again (no finger's, not parked). */
void bar_clock_moved(BarClock *b);
/* Whether the pointer on the bar's band keeps it whole now: not a finger's, and not one parked there before the bar
 * came by itself (it would keep the bar on the game for good while nobody moves it). */
int bar_clock_pointer_counts(const BarClock *b);
/* Whether it is wanted whole now (after that it slides up). */
int bar_clock_whole(const BarClock *b, double now);
/* While the bar shows, whether the pointer is looked for now (a pointer on it keeps it whole BAR_STAY_MS more): ten
 * times a second by the clock, so every frame when frames come slower. Counted in frames (every sixth) it was looked
 * for less often than its stay when a slow game drew fewer than 10 frames a second, and the bar went from under a
 * pointer resting on it. `last` holds the last look's time. */
#define BAR_LOOK_MS 100.0
int bar_look_due(double *last, double now);

/* The toast: hanging from the game's top edge in the middle, as wide as its words need (`text_w` pixels), its right end
 * kept a gap left of the menu and the question, which hang under the bar's right end (moved left on a screen too
 * narrow). */
Box toast_box(int area_w, int area_h, float text_w);
/* The frame rate chip's plate's height at a unit (FPS_PLATE game pixels, whole pixels), its tube's row (a whole pixel,
 * the unit's whole part, at least one) and its whole height (the plate and the tube's four rows: light, full, light,
 * a shade). */
float fps_plate_h(float u);
int fps_tube_row(float u);
float fps_height(float u);
/* The frame rate chip, fps_height tall and `width` pixels wide (look_fps_width at the area's unit), in its corner
 * (CORNER_*): at the foot its top on line 750 under the notes' rings, at the right where the game's FREE PLAY stood
 * (freeplay.c leaves it out), left of the result panel's frame line, and at the left after ID CARD, NET and PATCH; at
 * the top 6 down and 12 in from its side. */
Box fps_box(int area_w, int area_h, int corner, float width);
/* A half second's count of the game's frames as the chip shows it: whole (half a frame up, as the chip's words). */
int fps_whole(double fps);
/* Whether that count is under 60 (from 59.5 down): the game's frames fell behind its clock in that half second (its
 * notes later than its music by as much, until frame pacing catches them up); the chip's number then in the amber. */
int fps_short(double fps);
/* The chip's plate's opacity: nearly whole, as the launcher's cards are, so that its dark name tag stands off it and
 * its words read over the game's brightest screens: over white, its number 9.3:1, the amber 5.7:1 and its quieter
 * length 5.7:1 (the plate in the card's panel tone, look.h FPS_TINT); the game still shows through it a little. */
#define FPS_ALPHA 0.92f

/* The safety net's note: one line saying the picture's quality was lowered to keep `fps` frames a second (the rate
 * its frames ran at: 60, or 240 in a song at 240 Hz) and how, in the card's language (UTF-8), into `out`.
 * `aa_changed`: the anti-aliasing changed (to `aa`); otherwise the upscale filter (to bilinear). */
void note_words(int korean, int aa_changed, int aa, int fps, char *out, int size);

/* ------------------------------------------------------------------------------------------ the picture's place */

/* Where the game's picture goes in a client area of cw x ch pixels: the whole of it (`fill`), or the largest rectangle
 * of the game's own shape (1280:768, 5:3) centred in it, the rest bars on two sides. Whole pixels. */
typedef struct {
    int x, y, w, h;
} PicRect;
PicRect picture_rect(int cw, int ch, int fill);
/* The size the game is drawn at when it is drawn at the picture's size (OPENDMT3_RENDER=display, render.c): the
 * picture's place in a client of cw x ch (picture_rect), held in the picture's own shape to the device's largest
 * texture sides (max_w x max_h; 0 for no limit), and never smaller than the game's own 1280x768 (in a window that small
 * the game is drawn at its own size and shrunk after). */
void render_size_for(int cw, int ch, int fill, int max_w, int max_h, int *w, int *h);
/* The size the game is drawn at after a reset of the device: chosen anew (`chosen_w` x `chosen_h`, render_size_for's)
 * after the game's own reset, which makes its targets again; kept (`kept_w` x `kept_h`, the size before) after one of
 * openDMT3's own (`own`: the flip model's, for a window that changed size), which the game does not know of and through
 * which its targets made at the render size live on (a 9Ex reset keeps them). */
void render_size_after_reset(int own, int kept_w, int kept_h, int chosen_w, int chosen_h, int *w, int *h);
/* One of the game's coordinates (a rectangle's edge, in its pixels) on an axis of `from` pixels to one of `to`,
 * rounded to the nearest whole pixel, halves away from zero; the same sum turns it back (from and to swapped). */
long scale_edge(long v, int from, int to);
/* The display fix's own sums for the game's pointer (opendmt3/core/cabinet/display.py, hook_gcp): a point in client
 * pixels to the game's pixel, scaled from the client's size to 1280x768 with integer division. */
void game_from_client(int qx, int qy, int cw, int ch, int *gx, int *gy);
/* The point (client pixels) to hand those sums so they give the game pixel under the centre of client pixel (px, py)
 * in the picture shown at `r`: the pixel whose area holds that centre, as every upscale filter draws it there. Outside
 * the picture (a bar), the same mapping carried on: the game sees a point past its edge. */
void pointer_for_game(int px, int py, int cw, int ch, PicRect r, int *qx, int *qy);
/* The game pixel under the centre of client pixel (px, py) in the picture shown at `r`: the one the pointer reaches
 * through pointer_for_game and the display fix's sums, worked out at once (a finger's point, which goes to the game in
 * its own pixels). Outside the picture (a bar), past the game's edge as the pointer's is. */
void game_pixel_under(int px, int py, PicRect r, int *gx, int *gy);

/* ------------------------------------------------------------------------------------------------- slot index */

/* Where each key (a pointer, never NULL) sits in a table of the caller's, for up to half SLOT_INDEX_SIZE keys: open
 * addressing with linear probing and backward-shift deletion (no tombstones, so a long run's comings and goings keep
 * every look up a step or two). sound.c finds the game's sound buffers so, on each of its DirectSound calls, instead
 * of walking 4096 slots. */
#define SLOT_INDEX_SIZE 8192
typedef struct {
    const void *key[SLOT_INDEX_SIZE];
    int slot[SLOT_INDEX_SIZE];
} SlotIndex;
/* The slot of `key`, or -1. */
int slot_index_get(const SlotIndex *x, const void *key);
/* `key` at `slot` (a key already in it takes the new slot); 0 when the index is full. */
int slot_index_put(SlotIndex *x, const void *key, int slot);
/* `key` out of it (nothing when it is not in it). */
void slot_index_del(SlotIndex *x, const void *key);

/* ---------------------------------------------------------------------------------------- the process's room */

/* The 32-bit process's address space as a walk of its regions finds it, in address order (OPENDMT3_MEMORY_WATCH,
 * measuring only): what is free, reserved and committed, the largest free block (the largest piece that can still be
 * had at once: free regions next to each other are one block), and how many regions the walk read. */
enum { MEMORY_FREE = 0, MEMORY_RESERVED = 1, MEMORY_COMMITTED = 2 };
typedef struct {
    unsigned long long free, reserved, committed, largest_free;
    unsigned long long run;    /* the free block the walk is in now (0 after a region in use) */
    unsigned long regions;
} MemoryTally;
/* The next region of the walk, `size` bytes in one of the states above (any other state counts as committed: in use). */
void memory_tally_add(MemoryTally *t, unsigned long long size, int state);

/* Whether the n-th of the same thing happening again in a row is said in the log: the first, then the second, the
 * fourth, the eighth and on (a game that resets a device it cannot reset does so thousands of times a second, and a
 * line for each would fill the log). */
int log_repeat_due(long n);

/* ---------------------------------------------------------------------------------- the sound engine's period */

/* What became of asking Windows' shared sound engine for its shortest period on the game's output (engine.c), in the
 * order a start meets them; ENGINE_NAMES holds each one's word for the log and the launcher's note. */
enum {
    ENGINE_OFF,            /* the launcher's Low latency is off: nothing asked */
    ENGINE_NO_DEVICE,      /* the game's output not found among Windows' endpoints (or COM not there to look) */
    ENGINE_NO_CLIENT3,     /* the endpoint has no IAudioClient3 (Windows before 10): no way to ask */
    ENGINE_NO_ANSWER,      /* its periods not read, or an answer that breaks the API's own rules */
    ENGINE_NONE_SHORTER,   /* the driver's shortest period is its default: nothing to ask for */
    ENGINE_LOCKED,         /* another program's stream holds the engine at a period of its own */
    ENGINE_REFUSED,        /* the stream was refused for another reason (its HRESULT is in the report) */
    ENGINE_UNCHANGED,      /* the stream ran, but the engine kept its default period (as Wine does): let go */
    ENGINE_HELD,           /* the engine runs at the shorter period, held until the game ends */
    ENGINE_RESULTS
};
extern const char *const ENGINE_NAMES[ENGINE_RESULTS];

/* One start's report, every period in frames at the device's mix rate: GetSharedModeEnginePeriod's four numbers, the
 * engine's own period before the ask and after the stream started, the period asked (0: none), the last HRESULT. */
typedef struct {
    int result;            /* ENGINE_* */
    int chosen;            /* the launcher's chosen device (0: Windows' default output) */
    uint8_t device[16];    /* its DirectSound GUID as the game opened it (all 0: not known) */
    unsigned rate;         /* the device's mix format, frames a second (0: not read) */
    unsigned def, step, min, max;
    unsigned before, asked, got;
    unsigned long hr;
} EngineReport;

/* The period to ask for, from what IAudioClient3 says of the device's mix format: its minimum, made a whole number of
 * its fundamental step and kept within its maximum; 0 when there is nothing to ask: no period shorter than the
 * default, or an answer that breaks the API's own rules (a zero, the minimum past the maximum, the default outside
 * them; Wine's PulseAudio driver answers a minimum of 0). */
unsigned engine_period_ask(unsigned def, unsigned step, unsigned min, unsigned max);
/* Whether the engine's period after the stream started (`got`, 0: not read) is shorter than its default: only then is
 * the stream worth holding (a shorter period another program holds counts too: it stays while the game runs). */
int engine_period_held(unsigned def, unsigned got);
/* Frames at a rate, in milliseconds (0 when the rate is not known). */
double engine_ms(unsigned frames, unsigned rate);
/* The launcher's note (openDMT3-sound.txt beside the DLL), one line of words and numbers it reads back: "engine held
 * output=chosen device={...} rate=48000 default=480 step=16 min=128 max=480 before=480 asked=128 got=128
 * hr=0x00000000" (output=default for Windows' default output). */
void engine_note(const EngineReport *r, char *out, int size);

/* -------------------------------------------------------------------------------------------- the layer's slides */

/* How the bar comes down out of the game's top edge and goes back up into it, and the menu, the question and the notice
 * out from under its foot (layer.c moves them by it once a frame, on the frame's clock, so each step of the way is one
 * of the display's refreshes): a place from 0 (out of sight) to 1 (in place). A way down takes SLIDE_DOWN_MS and slows
 * into its place (a cubic ease out: a thing that arrives is watched); a way up takes SLIDE_UP_MS and gathers speed (a
 * quadratic ease in: a thing that leaves is not waited for). A way begun midway (the pointer back on a bar on its way
 * up) starts from where the part is and takes the share of the whole way's time its length is, so a turn never jumps.
 * With Windows' animation effects off a way takes no time: the part comes and goes at once. The same motion as
 * OpenDMTQ's bar, so the two products move alike. */
#define SLIDE_DOWN_MS 220.0
#define SLIDE_UP_MS 170.0
typedef struct {
    float from, to;        /* where the way set out from and where it is headed (0 or 1) */
    double began;          /* when it set out, ms of any one clock */
    double lasts;          /* how long the way takes, ms (0: at rest at `to`) */
} Slide;
/* At rest at `place` from now on, whatever it was doing. */
void slide_rest(Slide *s, float place);
/* Where it is at `now`: from 0 to 1. */
float slide_at(const Slide *s, double now);
/* Whether it is on its way at `now` (not yet where it is headed). */
int slide_moving(const Slide *s, double now);
/* Headed for `target` (0 or 1) from where it is at `now`; a way already headed there goes on as it is. `animate` 0
 * (Windows' animation effects off): there at once. */
void slide_aim(Slide *s, float target, double now, int animate);
/* The way down's pace and the way up's, from a share of the way's time: 0 at 0, 1 at 1, never back. */
float slide_ease_down(float t);
float slide_ease_up(float t);

/* The room under a part's foot that its soft shadow takes, in game pixels: a part slides by its own height and this,
 * so nothing of it shows at place 0, its shadow neither. */
#define SLIDE_SHADE 8.0f
/* How far below the game's top edge the bar's foot is at `place` (output pixels, 0 to bar_h; `shade` the room its
 * shadow takes, output pixels): what hangs from the bar (the menu, the question, the notice, the handle, a frame rate
 * chip in a top corner) hangs that much lower than at the top edge, and the handle fades as it grows. */
float slide_rows(float place, float bar_h, float shade);
/* The top of a part `h` tall that slides out from under a foot `rows` below the top edge (the top edge itself: 0): at
 * place 0 it is out of sight above the foot (its shadow too), at 1 its top is on the foot. The bar itself is such a
 * part under the top edge. */
float slide_top(float place, float rows, float h, float shade);

/* What a point of the game area is on (ui_hit's codes) while the bar and the panel slide: the bar and its chips
 * `bar_dy` from their places (negative: higher), the menu or the question `panel_dy` from theirs. The bar lies over the
 * panel (the panel slides out from under it), so on the bar a point is the bar's; above the game's top edge nothing of
 * the layer's. A press counts against the places the parts stood at when it was pressed, so a chip pressed while the
 * bar still comes down acts too. */
int ui_hit_moved(const UiLayout *l, float x, float y, float bar_dy, float panel_dy);

/* ---------------------------------------------------------------------------------------------- the sound's values */

/* The sound the player sets (the 0.4.0 list's #11), on the launcher's Sound page and in the in-game menu's sound panel
 * alike, kept in one file both write (sound.ini beside the launcher's settings, OPENDMT3_SOUND_FILE): the master
 * volume, the music's and the key sounds' (percent), and a five-band equaliser (whole dB, -12 to 12). */
#define EQ_BANDS 5
#define EQ_MAX_DB 12
enum { SOUND_MASTER = 0, SOUND_MUSIC, SOUND_KEYS, SOUND_EQ0, SOUND_VALUES = SOUND_EQ0 + EQ_BANDS };
typedef struct {
    int v[SOUND_VALUES];   /* master, music, keys in percent (0 to 100), then each band's gain in dB */
} SoundValues;
/* The bands' middles (a low shelf, three peaks, a high shelf) and each value's name in the file. */
extern const int EQ_HZ[EQ_BANDS];
extern const char *const SOUND_NAMES[SOUND_VALUES];
/* Everything at 100 % and flat. */
void sound_values_default(SoundValues *s);
/* A value kept within its range (percent 0 to 100, a band -12 to 12). */
int sound_value_clamp(int which, int value);
/* The file's one rule for a line, the launcher's too (client/sound_file.py, the shared table
 * tests/fixtures/sound_lines.txt): a value's name, '=', a decimal whole number of at most four ASCII digits with a minus
 * sign before it or not, within the value's range; spaces and tabs round each part, a \r at its end; a UTF-8 byte order
 * mark at the file's start skipped. Which value a line names (-1: none of them), and whether its value is one the rule
 * takes (`*value` set then). A line naming a value with anything else ("40abc", "0x20", "1_0", "+4", out of range) is
 * none the rule takes: as if it were not there, said in the log. */
int sound_line_value(const char *line, int len, int *value);
/* The file's lines read over `s` (a line that is not a value's, or one the rule does not take, left as `s` had it).
 * Returns a mask of the values the text named; *refused (if given) counts the lines naming a value the rule did not
 * take, and *first_refused (if given) points at the first of them. */
unsigned sound_values_parse(const char *text, SoundValues *s, int *refused, const char **first_refused);
/* The file again with the values in `changed` (a mask) set from `s` and every other line as it was (another writer's
 * value kept, a line the rule does not take kept too, a byte order mark at the start dropped): `old` the file as read
 * just now (NULL or empty: none yet), `out` the new text. Returns its length, or -1 when it does not fit; the room
 * needed is at most strlen(old) + SOUND_VALUES * 24 + 1. */
int sound_values_merge(const char *old, const SoundValues *s, unsigned changed, char *out, int size);

/* The game's own volume curve, measured at the last stage (the tutorial's music at
 * setting.ini's bgm_volume 96, 64 and 32 came out 4.88, 11.96 and 24.04 dB under 127, within 0.1 dB of this): the
 * value setting.ini gets for a percent (the launcher's values.to_game_volume: never 0), and its gain in dB,
 * 40 log10(value / 127), twice an amplitude's. The game applies bgm_volume to a song's music only (its menus' loops and
 * its short sounds are the same at any value), and never applies sfx_volume (its key sounds' own volumes, what it
 * writes into their buffers and the mix were the same at 127 and at 32). */
int game_volume_value(int percent);
double game_curve_db(int value);
/* A DirectSound volume (hundredths of a dB, 0 the loudest) for the song's music, which the game set to `game_v` from
 * setting.ini's value of the percent `launch`, with the percent moved to `now`: the game's own curve between the two
 * values (as the game started at `now` would play it), no louder than DirectSound's 0, silent at 0 %. */
long volume_moved(long game_v, int launch, int now);
/* Which volume a buffer of the game's follows: the song's music (a buffer of 10 s or more played once), the menus' (a
 * loop: no volume of the player's but the master's moves it, as the game's own bgm_volume leaves it), or the key
 * sounds' (the rest). A loop is known as one only at its play. */
enum { VOLUME_SONG = 0, VOLUME_KEYS = 1, VOLUME_MENU = 2 };
int volume_kind(int looping, unsigned long size, unsigned long bytes_a_second);
/* The volume a buffer of a kind plays at for the game's own `game_v`, its kind's percent at the game's start (`launch`,
 * what setting.ini had) and now: the song's music by volume_moved; the key sounds by the same curve from 100 %
 * whatever the game started at (the game never applies its own setting to them: their volume is openDMT3's alone);
 * the menus' loops as the game set them. */
long volume_for_kind(long game_v, int kind, int launch, int now);
/* Whether a buffer's volume must be set again at its play: its kind's volume moved (volume_for_kind's), or the kind its
 * volume was last set for (`applied`: kind + 1, 0 none yet) is not the one it has now (a loop whose volume the game set
 * before its first play was taken for a key sound or a song's music then). */
int volume_reapply(int applied, int kind_now, int moved_now);

/* The last stage of the game's sound, on its way to Windows (the mix's buffers, mix.c): the master volume and the
 * equaliser, five biquad filters (RBJ's cookbook) one after the other on each channel. The curve's highest gain over
 * the hearing range is taken off before it (an automatic preamp: a boost raises its band over the others, it never
 * takes the mix past where it was), and every sample is held within full scale after it. */
typedef struct {
    float b0, b1, b2, a1, a2;
} Biquad;
#define MIX_CHANNELS 8
typedef struct {
    int on;                /* anything to do: off (the buffers untouched) at 100 % and flat */
    float gain;            /* the master volume and the preamp, as one amplitude */
    float preamp_db;       /* the preamp: minus the curve's highest gain in dB (0 when nothing is raised) */
    int bands;             /* the bands not flat, in `band` */
    unsigned mask;         /* which of the five those are (bit b): a change of it starts the filters' state again */
    unsigned dropped;      /* bands not flat but left off: their middle at or above half the sample rate */
    Biquad band[EQ_BANDS];
} MixShape;
typedef struct {
    float z1[EQ_BANDS][MIX_CHANNELS], z2[EQ_BANDS][MIX_CHANNELS];
} MixState;
/* The shape for these values at a sample rate. */
void mix_shape(MixShape *m, const SoundValues *s, int rate);
/* The curve's gain in dB at `hz` (the bands only, no preamp or master), for the preamp and the tests. */
double mix_curve_db(const MixShape *m, double hz, int rate);
/* Run over interleaved samples in place: 32-bit float, or 16-bit and 32-bit whole numbers, each held within full scale.
 * After each run the state is cleaned: a value that is not a finite number (a NaN in the stream) starts the state
 * again, and one too small to be heard is taken to 0 (denormal numbers are slow on some processors). */
void mix_run_float(const MixShape *m, MixState *st, float *x, int frames, int channels);
void mix_run_s16(const MixShape *m, MixState *st, int16_t *x, int frames, int channels);
void mix_run_s32(const MixShape *m, MixState *st, int32_t *x, int frames, int channels);

/* ----------------------------------------------------------------------------------------- the native rate */

/* The native rate (native.c): the game's song states run at the display's refresh R, each of their frames a frame of
 * the game; every other state at 60, as before. The song states are those whose frame advances a score player (their
 * update calls the score player's update): the viewer's, the demo's, the guest's tutorial's, the tutorial's and the
 * main game's, by their class tables in the build measured. */
#define NATIVE_SONG_STATES 5
extern const uint32_t NATIVE_SONG_TABLES[NATIVE_SONG_STATES];
/* Whether a state's class table is a song state's. */
int native_song_state(uint32_t table);
/* The rate the song states run at: the display's refresh when openDMT3's clock runs (even pacing or the music lock),
 * above 61 Hz and up to NATIVE_HIGHEST, and no motion clarity needs 60 a second frames (CRT beam, black frames); 0
 * otherwise (60 everywhere, as before). */
#define NATIVE_HIGHEST 1000
int native_rate(int refresh_hz, int own_clock, int motion);
/* The motion clarity the native rate defers to: the player's choice only while its sub-frames run (`subframes`, the
 * refreshes each frame is shown over: 2 or more), else none. A CRT beam or black frames chosen on a screen that cannot
 * show them (144 Hz, VSync off, Windows' dynamic 60) leave the songs to the native rate, not at 60 for nothing. */
int native_motion(int motion, int subframes);
/* The game's screen's rates as Windows gives them (hooks.c screens_said; 0: not known): the rate programs are given
 * now, the highest of its modes at its size, the rate on its cable (whole hertz). */
typedef struct {
    int now, highest, signal;
} ScreenRates;
/* Why the native rate's line says what it says (native_line's answer), by the names the launcher's note gives them
 * (NATIVE_WHY_NAMES, native.c's openDMT3-songs.txt): the songs at the screen's rate; every state at 60 for the
 * client's own steps, the CRT beam or black frames, the display's rate, no rate known, the measuring switch, another
 * build of the game, a turn not written. */
enum {
    NATIVE_WHY_SCREEN,
    NATIVE_WHY_PACING,
    NATIVE_WHY_MOTION,
    NATIVE_WHY_DISPLAY,
    NATIVE_WHY_UNKNOWN,
    NATIVE_WHY_MEASURING,
    NATIVE_WHY_BUILD,
    NATIVE_WHY_TURNS,
    NATIVE_WHYS
};
extern const char *const NATIVE_WHY_NAMES[NATIVE_WHYS];
/* The native rate's one line in the log (native.c native_attach), into `out` (`n` bytes, cut to fit): the song states
 * at `rate` Hz (the rate they run at), the display's exact rate beside it where that is not its whole hertz (119.88 for
 * a mode of 119); or, with `rate` 0, every state at 60 and the first reason of these: the client's own steps
 * (`own_clock` 0), the CRT beam or black frames, the display's rate as read (`refresh_exact`, else its mode's whole
 * `refresh_hz`) where it is none of native_rate's, no rate read at all, the measuring switch (`off`), or why the game's
 * code was not turned (`not_turned` and its `turned_why`, NATIVE_WHY_BUILD or _TURNS). Where the songs run at the
 * screen's rate or the display's rate keeps them at 60, the one step in Windows' display settings that gives them more
 * by the screen's rates (`screen`, NULL for none; refresh_advice: a faster mode at its size, or the rate Windows'
 * dynamic refresh rate keeps from programs). Returns the reason, a NATIVE_WHY_*. */
int native_line(char *out, size_t n, int rate, int refresh_hz, double refresh_exact, int own_clock, int motion,
                int off, const char *not_turned, int turned_why, const ScreenRates *screen);
/* The 60 Hz ticks of a song state's frames, by the times the frames are shown (their ticks on the frame clock), so
 * its frame-counted parts step 60 a second in time at any rate, and on time again after a frame that came late: the
 * stretch's tick m is due m/60 s after its first (taken by the state's first frame, the one at 60 that began it); a
 * frame shown at `due` takes the ticks not yet taken that are due by half its period after it, so on time each tick
 * goes to the frame nearest it (every 2, 3, 4 frames at 120, 180, 240, every 2 or 3 at 144, never two in a frame). A
 * frame that would take more than NATIVE_TICKS_MOST (a stall or a hold of 100 ms and more) takes one, the ticks
 * counted again from it. Counter ticks throughout (`frequency` a second). */
#define NATIVE_TICKS_MOST 6
typedef struct {
    int64_t start;         /* the time of the stretch's first tick */
    int64_t taken;         /* the ticks taken so far, the first included */
} TickClock;
void tick_clock_start(TickClock *c, int64_t at);
int tick_clock_frame(TickClock *c, int64_t due, int64_t period, int64_t frequency);
/* The share of a 60th of a second a frame shown at `due` is past the stretch's last tick taken (0 to below 1; 0 with
 * no counter): how far the values a visual player steps at 60 have moved towards their next step (vp_between). */
float tick_clock_share(const TickClock *c, int64_t due, int64_t frequency);
/* The divisor of the song HUD's phase step (the game's 1/60 a draw, wrapped past 1: 61 draws, 61/60 s) at `rate`: 60
 * at 60 (the game's own), else 61 rate / 60 - 1/2, so the phase wraps after round(61 rate / 60) draws, 61/60 s within
 * half a frame, moving each frame. */
float native_hud_divisor(int rate);
/* The divisor for a draw shown `after` counter ticks after the one before, at `rate` with frames of `period`: a frame
 * on time native_hud_divisor's, one later in proportion smaller (a longer step: the phase keeps to the time shown); one
 * later than NATIVE_TICKS_MOST 60ths of a second, or sooner than a quarter of a frame, steps as one on time. */
float native_hud_step(int rate, int64_t after, int64_t period, int64_t frequency);

/* The visual players' kept elapsed times (native.c's turn of their update): each player's update is called by its
 * owner every frame with the frame's elapsed ms; it runs only on a frame with a 60 Hz tick, then with every ms passed
 * to it since it last ran, so its key frames step 60 a second and what it updates with time gets all of its time. A
 * player not updated in the frame before starts again with nothing kept (it was let be: hidden, stopped, new). Kept by
 * the player's address; a full table forgets the one updated longest ago. */
#define VP_GATHER_ROOM 4096
#define VP_GATHER_PROBES 16
typedef struct {
    uint32_t player;       /* the player's address (0: free) */
    int32_t kept;          /* the ms passed to it since it last ran */
    long frame;            /* the frame it was last updated in */
    long ran;              /* the frame its real update last ran in (-1: not since it was let be) */
} VpKept;
typedef struct {
    VpKept slot[VP_GATHER_ROOM];
    long forgot;           /* players forgotten for room (a table too small, counted for the log) */
} VpGather;
void vp_gather_start(VpGather *g);
/* A player's update with `dt` ms in frame `frame` with `ticks` 60 Hz ticks: how many times the real update runs now (0:
 * none, the ms kept), the first with *first_dt (every ms kept), any more with 0. *steady (when given): the player has
 * run and been updated in every frame since, so its values are those of its last step (vp_between may move them). */
int vp_gather(VpGather *g, uint32_t player, int dt, long frame, int ticks, int *first_dt, int *steady);
/* The frame a player's real update last ran in (-1: never, or not since it was let be, or not in the table). */
long vp_gather_ran(const VpGather *g, uint32_t player);

/* A visual player's drawn values between its 60 Hz steps (1b), on AMLib's CVisualPlayer as the build measured lays it
 * out. The player's block B (the player + 0xc) holds, for each layer L of its visual (at most VP_LAYERS), the values it
 * steps a frame at a time (B + L * 0x74, 29 floats: what each step adds to) and the ones drawn (B + 0x3a00 + L * 0x74,
 * copied from them at each step), the layer's key (word B + 0xb000 + 4 L; -1 once the layer is done), the frame the
 * last step was for (B + 0xb284), the next one's (B + 0xb288), and whether value 25 is the player's own (byte
 * B + 0xb290). The visual V holds its layers' count (word V + 0x18) and each layer at V + 0x20 + L * 0x7e0 (its keys'
 * count at word 0x1d9, their address at word 0x1da). A key (0x7c bytes) starts at its frame (word 0), sets the values
 * when the short at its byte 4 is 0, else adds its steps each frame (the float at word 2 + i to value i, for i 0 to 17
 * and 21 to 25). With the share f of a 60th of a second since the last step (0 < f < 1), each started, not done layer
 * moving by steps draws its values that far towards the next step: the step it is on, or the next key's when the next
 * step moves on to it (the layer's last key ends it with the step it is on); a key that sets holds them. The image (value
 * 18), the values never stepped, value 25 when the player's own, and the stepped values themselves are left as they
 * are: the next step draws exactly what the game's own does. Addresses are 32-bit, as the game's. */
#define VP_LAYERS 128
#define VP_BLOCK_AT 0xc
void vp_between(uint32_t visual, uint32_t block, float f);

/* --------------------------------------------------------------------------------------- measuring: the watch */

/* OPENDMT3_WATCH_ITEMS (watch.c, measuring only): values in the game's memory written a frame each into a file, each
 * found from a fixed address through pointers, so a sequence (a countdown, an animation's step, a fade, a tally) can be
 * timed against the frames at any rate. An item is NAME=BASE, then up to WATCH_STEPS steps >OFF (the 32-bit word at the
 * address so far read as a pointer; none when it is 0; with @VT only when that object's first word, its table, is VT;
 * then OFF added), then :TYPE (i32 when none: i8 u8 i16 u16 i32 u32 x32 f32 f64). Numbers are hexadecimal, 0x
 * optional; items are split by ';'. Example: dt=80dad8>14>18:f64 (the current state's timer's elapsed ms). */
#define WATCH_ITEMS 64
#define WATCH_STEPS 8
#define WATCH_NAME 24
enum { WATCH_I32 = 0, WATCH_U32, WATCH_X32, WATCH_I8, WATCH_U8, WATCH_I16, WATCH_U16, WATCH_F32, WATCH_F64 };
typedef struct {
    char name[WATCH_NAME]; /* the column's name */
    uint32_t base;         /* the fixed address the chain starts at */
    int steps;             /* the steps through pointers */
    uint32_t off[WATCH_STEPS]; /* each step's offset, added to the pointer read */
    uint32_t table[WATCH_STEPS]; /* each step's object's table asked for (0: any) */
    int type;              /* WATCH_* */
} WatchItem;
/* The items in `text` into `items` (room for `room`): how many, or -1 when any of them is not as described. */
int watch_parse(const char *text, WatchItem *items, int room);
/* How many bytes an item's value takes. */
int watch_size(int type);
/* The value read (`size` bytes of watch_size's) as text for the file (`out`, room for `room`). */
void watch_format(int type, const void *value, char *out, size_t room);

#endif
