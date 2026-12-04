/*
 * The in-game layer's decisions (logic.h): no Windows calls here, so the native tests check each one.
 */
#include "logic.h"
#include "postmath.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Windows' virtual-key numbers the layer reads (winuser.h), written out so this file needs no Windows header. */
#define K_LBUTTON 0x01
#define K_RBUTTON 0x02
#define K_TAB 0x09
#define K_RETURN 0x0D
#define K_ESCAPE 0x1B
#define K_SPACE 0x20
#define K_LEFT 0x25
#define K_UP 0x26
#define K_RIGHT 0x27
#define K_DOWN 0x28

/* The corners' names, in the order of CORNER_* (the launcher's words for them, values.py FPS_POSITIONS). */
static const char *const CORNER_NAMES[4] = {"top_left", "top_right", "bottom_left", "bottom_right"};

void settings_default(Settings *s)
{
    memset(s, 0, sizeof *s);
    /* Our pointer is on unless the launcher says the game hides it (a touch screen). */
    s->cursor = 1;
    /* The chip's corner: the one that covers none of the game's own labels on any of its screens (logic.h). */
    s->fps_corner = CORNER_BOTTOM_RIGHT;
    /* The picture's defaults, as the launcher's (values.py): the ones that looked best on this game's frames. */
    s->upscale = UPSCALE_DEFAULT;
    s->sharpness = SHARPNESS_DEFAULT;
    s->antialiasing = AA_DEFAULT;
    /* The sound engine's shortest period is asked for unless the launcher says not to (engine.c). */
    s->low_latency = 1;
}

/* Text equal to `word`, whatever its case. */
static int same(const char *a, const char *word)
{
    for (; *a && *word; a++, word++)
        if (tolower((unsigned char)*a) != tolower((unsigned char)*word))
            return 0;
    return *a == *word;
}

const char *const SETTINGS_NAMES[] = {"OPENDMT3_LANGUAGE", "OPENDMT3_CURSOR", "OPENDMT3_PACING", "OPENDMT3_FPS",
                                      "OPENDMT3_FPS_POSITION", "OPENDMT3_SOUND_DEVICE", "OPENDMT3_UPSCALE",
                                      "OPENDMT3_SHARPNESS", "OPENDMT3_ANTIALIASING", "OPENDMT3_PICTURE_SHAPE",
                                      "OPENDMT3_PASS_TIMES", "OPENDMT3_LOW_LATENCY", "OPENDMT3_SOUND_PATH",
                                      "OPENDMT3_RENDER", "OPENDMT3_AUDIO_OFFSET", "OPENDMT3_MOTION_CLARITY",
                                      "OPENDMT3_FLIP_MODEL", "OPENDMT3_BRIGHTNESS", "OPENDMT3_CONTRAST",
                                      "OPENDMT3_SATURATION", "OPENDMT3_GAMMA", "OPENDMT3_BARS",
                                      "OPENDMT3_TEXTURES",
                                      /* The sound's values, read by soundset.c itself (settings_read passes them). */
                                      "OPENDMT3_SOUND_VALUES"};

/* The sound paths' names, in the order of SOUND_PATH_* (the launcher's words for them, values.py SOUND_PATHS). */
const char *const SOUND_PATH_NAMES[SOUND_PATHS] = {"directsound", "openal", "openal-exclusive"};
const int SETTINGS_COUNT = sizeof SETTINGS_NAMES / sizeof SETTINGS_NAMES[0];

/* One of the picture's tone's four: a whole number from -TONE_MOST to TONE_MOST; anything else leaves it. */
static void read_tone(const char *value, int *to)
{
    char *end = NULL;
    long v = strtol(value, &end, 10);
    if (end && end != value && !*end && v >= -TONE_MOST && v <= TONE_MOST)
        *to = (int)v;
}

void settings_read(Settings *s, const char *name, const char *value)
{
    if (!name || !value)
        return;
    if (!strcmp(name, "OPENDMT3_LANGUAGE")) {
        /* Korean only when asked for; anything else is the launcher's first language, English. */
        s->korean = same(value, "ko");
    } else if (!strcmp(name, "OPENDMT3_CURSOR")) {
        /* "off": the launcher's touch-screen choice; the game's own pointer rules stay. */
        s->cursor = !same(value, "off");
    } else if (!strcmp(name, "OPENDMT3_PACING")) {
        /* "even": openDMT3's clock; "music": that clock led by a song's music while one plays; anything else the
         * client's own steps. */
        s->music_lock = same(value, "music");
        s->even_pacing = s->music_lock || same(value, "even");
    } else if (!strcmp(name, "OPENDMT3_FPS")) {
        s->show_fps = same(value, "on");
    } else if (!strcmp(name, "OPENDMT3_FPS_POSITION")) {
        /* A known corner's name; anything else leaves the default. */
        int c = corner_from_name(value);
        if (c >= 0)
            s->fps_corner = c;
    } else if (!strcmp(name, "OPENDMT3_UPSCALE")) {
        /* A known filter's name; anything else leaves the default. */
        int u = upscale_from_name(value);
        if (u >= 0)
            s->upscale = u;
    } else if (!strcmp(name, "OPENDMT3_ANTIALIASING")) {
        int a = aa_from_name(value);
        if (a >= 0)
            s->antialiasing = a;
        /* Supersampled, the game draws at the screen's size and above: whatever OPENDMT3_RENDER says (the launcher says
         * the same). */
        if (aa_pixels(s->antialiasing) > 1)
            s->render_display = 1;
    } else if (!strcmp(name, "OPENDMT3_SHARPNESS")) {
        /* Whole numbers 0 to 100 only; anything else leaves the default. */
        char *end = NULL;
        long v = strtol(value, &end, 10);
        if (end && end != value && !*end && v >= 0 && v <= 100)
            s->sharpness = (int)v;
    } else if (!strcmp(name, "OPENDMT3_BRIGHTNESS")) {
        read_tone(value, &s->tone.brightness);
    } else if (!strcmp(name, "OPENDMT3_CONTRAST")) {
        read_tone(value, &s->tone.contrast);
    } else if (!strcmp(name, "OPENDMT3_SATURATION")) {
        read_tone(value, &s->tone.saturation);
    } else if (!strcmp(name, "OPENDMT3_GAMMA")) {
        read_tone(value, &s->tone.gamma);
    } else if (!strcmp(name, "OPENDMT3_PICTURE_SHAPE")) {
        /* "fill" stretches; anything else keeps the game's shape (the default). */
        s->fill = same(value, "fill");
    } else if (!strcmp(name, "OPENDMT3_BARS")) {
        /* A known name; anything else leaves the default, dark. */
        int b = bars_from_name(value);
        if (b >= 0)
            s->bars = b;
    } else if (!strcmp(name, "OPENDMT3_TEXTURES")) {
        /* "2x"; anything else leaves the game's own pictures (the default). */
        s->textures_2x = textures_from_name(value) == TEXTURES_2X;
    } else if (!strcmp(name, "OPENDMT3_AUDIO_OFFSET")) {
        /* Whole milliseconds 0 to AUDIO_OFFSET_MAX only; anything else leaves the default (none). */
        char *end = NULL;
        long v = strtol(value, &end, 10);
        if (end && end != value && !*end && v >= 0 && v <= AUDIO_OFFSET_MAX)
            s->audio_offset = (int)v;
    } else if (!strcmp(name, "OPENDMT3_MOTION_CLARITY")) {
        /* "crt" the rolling beam, "bfi" black frames; anything else leaves it off (the default; the smooth line is no
         * choice: it runs by itself where the native rate does not). */
        s->motion = same(value, "crt") ? MOTION_CRT : same(value, "bfi") ? MOTION_BFI : MOTION_OFF;
    } else if (!strcmp(name, "OPENDMT3_FLIP_MODEL")) {
        /* "on" asks for the flip model; anything else leaves the copy model (the default). */
        s->flip = same(value, "on");
    } else if (!strcmp(name, "OPENDMT3_PASS_TIMES")) {
        /* "on" measures the picture's GPU time by pass; anything else leaves it off (the default). */
        s->pass_times = same(value, "on");
    } else if (!strcmp(name, "OPENDMT3_RENDER")) {
        /* "display" draws the game at the picture's size in the window; anything else at its own (the default). */
        s->render_display = same(value, "display") || aa_pixels(s->antialiasing) > 1;
    } else if (!strcmp(name, "OPENDMT3_SOUND_DEVICE")) {
        /* A GUID: that device; empty or not a GUID: Windows' default output. */
        s->has_device = parse_guid(value, s->device);
    } else if (!strcmp(name, "OPENDMT3_LOW_LATENCY")) {
        /* "off" leaves Windows' sound engine at its own period; anything else keeps the default, on. */
        s->low_latency = !same(value, "off");
    } else if (!strcmp(name, "OPENDMT3_SOUND_PATH")) {
        /* A known path's name; anything else leaves Windows' own DirectSound (the default). */
        for (int i = 0; i < SOUND_PATHS; i++)
            if (same(value, SOUND_PATH_NAMES[i]))
                s->sound_path = i;
    }
}

int corner_from_name(const char *name)
{
    if (!name)
        return -1;
    /* The launcher's four names, in any case. */
    for (int i = 0; i < 4; i++)
        if (same(name, CORNER_NAMES[i]))
            return i;
    return -1;
}

/* One hexadecimal digit's value, or -1. */
static int hex(int c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    c = tolower(c);
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    return -1;
}

int parse_guid(const char *text, uint8_t out[16])
{
    if (!text)
        return 0;
    size_t n = strlen(text);
    /* The braces are optional; without them the text is 36 characters. */
    if (n == 38 && text[0] == '{' && text[37] == '}') {
        text++;
        n = 36;
    }
    if (n != 36)
        return 0;
    /* 32 digits in groups of 8-4-4-4-12, hyphens between the groups. */
    uint8_t raw[16];
    int digits = 0;
    for (size_t i = 0; i < 36; i++) {
        if (i == 8 || i == 13 || i == 18 || i == 23) {
            if (text[i] != '-')
                return 0;
            continue;
        }
        int v = hex((unsigned char)text[i]);
        if (v < 0)
            return 0;
        /* Two digits a byte, the first one the high half. */
        if (digits % 2 == 0)
            raw[digits / 2] = (uint8_t)(v << 4);
        else
            raw[digits / 2] |= (uint8_t)v;
        digits++;
    }
    /* The text writes Data1 (4 bytes), Data2 and Data3 (2 each) high byte first; the structure keeps them low byte
     * first. Data4 (8 bytes) stays in order. */
    out[0] = raw[3];
    out[1] = raw[2];
    out[2] = raw[1];
    out[3] = raw[0];
    out[4] = raw[5];
    out[5] = raw[4];
    out[6] = raw[7];
    out[7] = raw[6];
    memcpy(out + 8, raw + 8, 8);
    return 1;
}

void format_guid(const uint8_t in[16], char out[39])
{
    /* The reverse of parse_guid: Data1-3 read low byte first. */
    snprintf(out, 39, "{%02X%02X%02X%02X-%02X%02X-%02X%02X-%02X%02X-%02X%02X%02X%02X%02X%02X}", in[3], in[2], in[1],
             in[0], in[5], in[4], in[7], in[6], in[8], in[9], in[10], in[11], in[12], in[13], in[14], in[15]);
}

void pacer_rate(Pacer *p, int64_t frequency, int fps)
{
    /* The period alone: the next tick stays where it is (0 still means no frame yet). */
    p->period = fps > 0 && frequency > 0 ? frequency / fps : 0;
}

void pacer_period(Pacer *p, int64_t period)
{
    /* The period alone, as pacer_rate (0 still means no frame yet). */
    p->period = period > 0 ? period : 0;
}

int64_t rate_period(int64_t frequency, double rate)
{
    if (frequency <= 0 || !(rate > 0.0))
        return 0;
    /* Cut, as pacer_rate's whole division cuts it (a whole rate's period exactly as before): 10 MHz at 119.88 is
     * 83 416.75 ticks, 83 416. */
    return (int64_t)((double)frequency / rate);
}

int present_handed(int every, long frame)
{
    /* Every frame, as ever: the switch unset (below 0) or 1. */
    if (every < 0 || every == 1)
        return 1;
    /* None at all: every frame made and timed, none shown. */
    if (every == 0)
        return 0;
    /* The Nth, the 2Nth and on (the first frames not: the count needs no start of its own). */
    return frame > 0 && frame % every == 0;
}

int64_t refresh_follow(int64_t *refresh, int64_t *kept, int64_t ticks)
{
    /* No period (no rate read): nothing changes, nor do the sub-frames. */
    if (ticks <= 0)
        return 0;
    /* Kept aside for a display that follows the frames: aside still, at the new rate for when it is given back. */
    if (*kept)
        *kept = ticks;
    /* Running: at the new rate from the next frame on. */
    else if (*refresh)
        *refresh = ticks;
    /* Stopped (the raster did not move): stays stopped, and so do the sub-frames that stopped with it. */
    return *refresh || *kept ? ticks : 0;
}

double display_rate_exact(int mode_hz, double signal_hz)
{
    if (mode_hz <= 0)
        return 0.0;
    /* The signal's own rate when it is this mode's (whole hertz rounded down, or up as some drivers give it). */
    if (signal_hz > 0.0 && signal_hz - (double)mode_hz > -1.0 && signal_hz - (double)mode_hz < 1.0)
        return signal_hz;
    return (double)mode_hz;
}

double refresh_phase_at(int64_t now, int64_t origin, int64_t period_milli)
{
    if (period_milli <= 0)
        return -1.0;
    /* Thousandths of the counter's ticks since the first refresh, taken modulo a refresh's, all in whole numbers. */
    int64_t since = (now - origin) * 1000;
    int64_t in = since % period_milli;
    if (in < 0)
        in += period_milli;
    return (double)in / (double)period_milli;
}

void pacer_start(Pacer *p, int64_t frequency, int fps)
{
    /* No limit (or no clock): a period of 0 never waits. */
    p->period = fps > 0 && frequency > 0 ? frequency / fps : 0;
    p->next = 0;
}

int64_t pacer_wait(Pacer *p, int64_t now)
{
    if (p->period <= 0)
        return 0;
    /* The first frame goes at once and starts the count. */
    if (p->next == 0) {
        p->next = now + p->period;
        return 0;
    }
    int64_t wait = p->next - now;
    if (wait > 0) {
        /* Early: wait for its time, and the next one is a period after it (even spacing, no drift). */
        p->next += p->period;
        return wait;
    }
    if (-wait > p->period) {
        /* More than a frame late (a load, a stall): start again from now instead of hurrying to catch up. */
        p->next = now + p->period;
    } else {
        /* A little late: on at once, the count kept so the average stays at the limit. */
        p->next += p->period;
    }
    return 0;
}

void music_lock_start(MusicLock *m)
{
    m->smooth = 0;
    m->primed = 0;
}

int64_t music_lock_step(MusicLock *m, double ahead_ms, int64_t period)
{
    return music_lock_step_at(m, ahead_ms, period, GAME_FPS);
}

int64_t music_lock_step_at(MusicLock *m, double ahead_ms, int64_t period, int fps)
{
    /* The share each new reading takes: a tenth at 60 a second, at another rate the share that weighs it the same over
     * the same time (what is left after a 60th of a second, 0.9, is 0.9^(60/fps) a frame). */
    double share = fps > 0 && fps != GAME_FPS ? 1.0 - pow(0.9, (double)GAME_FPS / (double)fps) : 0.1;
    /* The first reading as it is; then that share of each new one (the cursor's steps average out). */
    m->smooth = m->primed ? m->smooth * (1.0 - share) + ahead_ms * share : ahead_ms;
    m->primed = 1;
    double e = m->smooth;
    /* Within 1 ms: nothing to correct (less than the cursor's own steps). */
    if (e > -1.0 && e < 1.0)
        return 0;
    /* A twentieth of the distance a frame: a drift goes in about a second, with no step a player sees. */
    double ms = e * 0.05;
    /* Small drifts at most 1 ms a frame; a stall's distance (over 50 ms) at most 4 ms a frame (a quarter of a frame). */
    double most = (e > 50.0 || e < -50.0) ? 4.0 : 1.0;
    if (ms > most)
        ms = most;
    if (ms < -most)
        ms = -most;
    /* Milliseconds of a 60 a second frame to the counter's ticks of this one (a period of 1000/60 ms gives the ms
     * themselves; at another rate the share its period is of one: the limits and the twentieth are the same a
     * second). */
    return (int64_t)(ms * (double)period * 60.0 / 1000.0);
}

double music_lock_most(const MusicLock *m)
{
    /* The same bounds as music_lock_step's: a stall's distance (over 50 ms, or not read yet) 4 ms, a drift 1 ms. */
    if (!m->primed || m->smooth > 50.0 || m->smooth < -50.0)
        return 4.0;
    return 1.0;
}

void song_lock_start(SongLock *s)
{
    /* No song locked yet, nothing read, at the game's own rate until told another. */
    s->fps = 0;
    s->song = -1;
    s->base = 0;
    s->fresh = 1;
    s->playing = 0;
    music_lock_start(&s->lock);
}

void song_lock_pause(SongLock *s)
{
    /* The readings from before (a reset's stall, a gap) say nothing of the next one: started again then. The song and
     * its start stay, so the same song goes on from its own start. */
    s->fresh = 1;
    s->playing = 0;
}

int64_t song_lock_frame(SongLock *s, long started, double ahead, int64_t period, int *began, double *off)
{
    *began = 0;
    if (started != s->song) {
        /* A new song: its first distance is how the game itself started the music against its frames; kept for it. */
        s->song = started;
        s->base = ahead;
        s->fresh = 1;
        *began = 1;
    }
    /* The first frame of a song, or the first after a reset or a gap: the readings start again (the song's start
     * kept). */
    if (s->fresh) {
        music_lock_start(&s->lock);
        s->fresh = 0;
    }
    s->playing = 1;
    /* The frames kept where the game's own start put them against the music: the lock wins back any distance from it
     * (1 ms a frame, 4 ms while over 50 ms away). */
    *off = ahead - s->base;
    return music_lock_step_at(&s->lock, *off, period, s->fps > 0 ? s->fps : GAME_FPS);
}

void chart_lag_start(ChartLag *c)
{
    /* Nothing seen: the next frame starts the lag at none. */
    memset(c, 0, sizeof *c);
}

int64_t chart_clock_frame(ChartClock *c, int64_t now, int64_t due, int64_t freq)
{
    int64_t at = now, most = freq * CHART_CLOCK_MOST / 1000;
    if (due <= 0) {
        c->on = 0;
    } else {
        int64_t off = due - now - c->lead;
        if (!c->on || off > most || off < -most)
            c->lead = due - now;
        else
            /* A thirty-second of it a frame: an eighth of a second at 240 frames a second, half at 60. */
            c->lead += off / 32;
        c->on = 1;
        at = due - c->lead;
    }
    /* Never back (a lead taken anew); a time far back is another clock's (a test's, a PC that slept). */
    if (at < c->last && c->last - at < 4 * most)
        at = c->last;
    c->last = at;
    return at;
}

void chart_music_stop(ChartMusic *c)
{
    memset(c, 0, sizeof *c);
}

void chart_music_gave_up(ChartMusic *c)
{
    /* What it is off by now belongs to it from here on. */
    c->base += (int64_t)(c->away_sum / (c->away > 0 ? c->away : 1) * 10000.0);
    c->away = c->away_sum = 0;
    c->off = 0;
}

void chart_music_moved(ChartMusic *c)
{
    /* Its cursor stands for a moment, as at its start: what it was off by is gone. */
    c->before = 0;
    c->away = c->away_sum = 0;
    c->off = 0;
}

void chart_music_keep(ChartMusic *c, int64_t base)
{
    c->off += (double)(c->base - base) / 10000.0;
    c->base = base;
}

double chart_usual(ChartUsual *u, double behind)
{
    u->behind[u->n++ % CHART_USUAL_SONGS] = behind;
    int n = u->n < CHART_USUAL_SONGS ? u->n : CHART_USUAL_SONGS;
    /* Their middle (of two, the earlier: a sound is held up, never early). */
    double in_order[CHART_USUAL_SONGS];
    for (int i = 0; i < n; i++) {
        int k = i;
        for (; k > 0 && in_order[k - 1] > u->behind[i]; k--)
            in_order[k] = in_order[k - 1];
        in_order[k] = u->behind[i];
    }
    double middle = in_order[(n - 1) / 2], sum = 0;
    int near = 0;
    for (int i = 0; i < n; i++)
        if (in_order[i] - middle < CHART_USUAL_NEAR && middle - in_order[i] < CHART_USUAL_NEAR) {
            sum += in_order[i];
            near++;
        }
    return sum / near;
}

int64_t chart_music_frame(ChartMusic *c, long song, int64_t at, double ms, double place, double *seek)
{
    *seek = 0;
    if (!c->on || c->song != song) {
        chart_music_stop(c);
        c->on = 1;
        c->song = song;
    }
    /* A frame of no length, or a gap (a load, a hold): its reading weighs no more than a frame's of 50 ms. */
    if (!(ms > 0))
        return 0;
    if (ms > 50)
        ms = 50;
    c->before += ms;
    /* The device's own start, or its place just set: its cursor stands, or goes in a longer step. */
    if (c->before < CHART_MUSIC_SKIP)
        return 0;
    /* The two times as whole numbers first: only their small difference becomes a float. */
    int64_t apart = at - (int64_t)(place * 10000.0);
    if (!c->based) {
        if (c->weight == 0)
            c->base = apart;
        c->sum += (double)(apart - c->base) / 10000.0 * ms;
        c->weight += ms;
        if (c->weight >= CHART_MUSIC_START) {
            c->base += (int64_t)(c->sum / c->weight * 10000.0);
            c->based = 1;
            c->before = CHART_MUSIC_SKIP;
        }
        return 0;
    }
    double off = (double)(apart - c->base) / 10000.0;
    if (off > CHART_MUSIC_FAR || off < -CHART_MUSIC_FAR) {
        /* Far off by as much as the readings before it, or the first: one that still grows is a sound that still stands,
         * which is waited for. */
        if (c->away > 0 && (off > c->away_first + 25 || off < c->away_first - 25))
            c->away = c->away_sum = 0;
        if (c->away <= 0)
            c->away_first = off;
        c->away_sum += off * ms;
        c->away += ms;
        if (c->away >= 250) {
            if (c->seeks >= CHART_MUSIC_SEEKS) {
                chart_music_gave_up(c);
            } else {
                *seek = c->away_sum / c->away;
                c->seeks++;
            }
        }
        return 0;
    }
    c->away = c->away_sum = 0;
    c->off += (off - c->off) * (ms / 1000.0);
    /* Won back at what it is off by in a second, at most 10 ms a second. */
    double step = c->off;
    step = (step > 10.0 ? 10.0 : step < -10.0 ? -10.0 : step) * (ms / 1000.0);
    c->off -= step;
    return -(int64_t)(step * 10000.0);
}

uint32_t chart_lag_ticks(int offset_ms, double ms_per_tick)
{
    /* No offset, or a tempo not read (none, or not a number, which fails every comparison): no lag. */
    if (offset_ms <= 0 || !(ms_per_tick > 0))
        return 0;
    /* The nearest whole tick: within half a tick of the offset (1.3 ms at a tick of 2.6 ms). */
    double ticks = (double)offset_ms / ms_per_tick + 0.5;
    /* A tick of under a thousandth of a millisecond would make a lag past any song: held at a million. */
    if (ticks > 1e6)
        ticks = 1e6;
    return (uint32_t)ticks;
}

int64_t counter_units(int64_t ticks, int64_t freq)
{
    /* The whole seconds and the rest apart, so no product passes 64 bits (a rest under `freq` times 1e7). */
    if (freq <= 0)
        return 0;
    return (ticks / freq) * 10000000 + (ticks % freq) * 10000000 / freq;
}

double counter_ms_since(int64_t ticks, int64_t base, int64_t freq)
{
    /* The difference in whole ticks first; only it, small, becomes a float. */
    if (freq <= 0)
        return 0.0;
    return (double)(ticks - base) * 1000.0 / (double)freq;
}

int picture_difference(const uint8_t *a, int pitch_a, const uint8_t *b, int pitch_b, int w, int h, long *at)
{
    int most = 0;
    if (at)
        *at = -1;
    for (int y = 0; y < h; y++) {
        const uint8_t *ra = a + (size_t)y * (size_t)pitch_a, *rb = b + (size_t)y * (size_t)pitch_b;
        for (int x = 0; x < w; x++) {
            /* Blue, green and red; the fourth byte is never shown. */
            for (int c = 0; c < 3; c++) {
                int d = ra[4 * x + c] - rb[4 * x + c];
                d = d < 0 ? -d : d;
                if (d > most) {
                    most = d;
                    if (at)
                        *at = (long)y * w + x;
                }
            }
        }
    }
    return most;
}

int press_values(const char *text, int *ms, int most)
{
    int n = 0;
    const char *at = text;
    while (*at) {
        /* A number of digits only, then a comma or the end. */
        if (!isdigit((unsigned char)*at) || n >= most)
            return 0;
        long v = 0;
        while (isdigit((unsigned char)*at)) {
            v = v * 10 + (*at - '0');
            /* Past the most: not a value (and no number can grow without end). */
            if (v > PRESS_LATE_MAX)
                return 0;
            at++;
        }
        ms[n++] = (int)v;
        if (*at == ',')
            at++;
        else if (*at)
            return 0;
        /* A comma at the end leaves nothing after it: not a list. */
        if (at > text && at[-1] == ',' && !*at)
            return 0;
    }
    return n;
}

double chart_lag_peek(const ChartLag *c, double real, uint32_t target)
{
    /* No frame seen: no lag yet. */
    if (!c->primed || real < (double)c->real)
        return real;
    /* The quarters grown since the last frame, up to the target's; a smaller target at once, as the frames do. */
    double q = (double)c->quarters + (real - (double)c->real);
    if (q > (double)target * 4.0)
        q = (double)target * 4.0;
    double shown = real - q / 4.0;
    /* Never back from the last frame's count shown. */
    return shown < (double)c->shown ? (double)c->shown : shown;
}

uint32_t chart_lag_frame(ChartLag *c, uint32_t real, uint32_t target)
{
    /* The first frame of a score, or its count gone back (the game set it back): the lag starts again at none. */
    if (!c->primed || real < c->real) {
        c->primed = 1;
        c->quarters = 0;
        c->real = real;
        c->shown = real;
        return real;
    }
    /* A quarter of a tick of lag for each tick counted since the last frame, up to the target's; a smaller target
     * takes the lag down to it at once. In 64 bits: no count and no target can wrap it. */
    uint64_t q = (uint64_t)c->quarters + (real - c->real);
    uint64_t most = (uint64_t)target * 4;
    if (q > most)
        q = most;
    c->quarters = (uint32_t)q;
    uint32_t lag = c->quarters / 4;
    /* Never below 0 (a lag past the count), never back from the last frame's. */
    uint32_t shown = lag < real ? real - lag : 0;
    if (shown < c->shown)
        shown = c->shown;
    c->real = real;
    c->shown = shown;
    return shown;
}

int64_t display_lock_step(double phase, int64_t refresh_ticks)
{
    if (phase < 0 || refresh_ticks <= 0)
        return 0;
    /* How far from the middle of its refresh the tick fell (-0.5 to 0.5 of a refresh). */
    double off = phase - 0.5;
    /* Near the middle: left as it is (the counter and the display drift apart slowly). */
    if (off > -0.125 && off < 0.125)
        return 0;
    /* A sixteenth of the distance, at most a 64th of a refresh a frame (under 0.07 ms at 240 Hz): late in the refresh
     * moves the next tick earlier, early moves it later. */
    double move = off / 16.0;
    if (move > 1.0 / 64.0)
        move = 1.0 / 64.0;
    if (move < -1.0 / 64.0)
        move = -1.0 / 64.0;
    return (int64_t)(-move * (double)refresh_ticks);
}

int catchup_display(int vsync, int hz)
{
    /* VSync on and a known refresh under CATCHUP_HZ: its refreshes are at most a millisecond a frame shorter than a
     * frame (1000/64 = 15.6 ms), so frames sooner than that never show. VSync off, or no rate known: frames go out as
     * the lock's ticks say. */
    return vsync && hz > 0 && hz < CATCHUP_HZ;
}

void catchup_start(CatchUp *c)
{
    memset(c, 0, sizeof *c);
}

/* The median of the readings kept (CATCHUP_READINGS of them, odd: the middle one in order). */
static double catchup_median(const CatchUp *c)
{
    double v[CATCHUP_READINGS];
    memcpy(v, c->read, sizeof v);
    /* Insertion sort: five numbers. */
    for (int i = 1; i < CATCHUP_READINGS; i++) {
        double x = v[i];
        int k = i - 1;
        for (; k >= 0 && v[k] > x; k--)
            v[k + 1] = v[k];
        v[k + 1] = x;
    }
    return v[CATCHUP_READINGS / 2];
}

int catchup_frame(CatchUp *c, double behind_ms, int may)
{
    /* The frame shown is the catch-up's too while one runs. */
    if (c->running)
        c->frames++;
    /* After a frame too late: the rest counts down with each frame shown. */
    if (c->rest > 0)
        c->rest--;
    /* The reading kept, the oldest out once the window is full. */
    c->read[c->at] = behind_ms;
    c->at = (c->at + 1) % CATCHUP_READINGS;
    if (c->n < CATCHUP_READINGS)
        c->n++;
    /* A window's worth since the last frame left unshown (or tried), or no decision yet: that spaces the skips. */
    if (c->n < CATCHUP_READINGS)
        return 0;
    double behind = catchup_median(c);
    const double frame = 1000.0 / GAME_FPS;
    if (behind <= frame) {
        /* Within a frame: nothing to win back by a whole frame (and a catch-up running is over). */
        if (c->running) {
            c->running = 0;
            c->to_ms = behind;
            c->done = 1;
        }
        return 0;
    }
    /* More than a frame behind, but not now: a panel up, the display or its refresh not known, a rest after a frame
     * too late, or too many of those this song. The readings go on. */
    if (!may || c->rest > 0 || c->late_song >= CATCHUP_LATE)
        return 0;
    if (!c->running) {
        /* A catch-up begins: its numbers from here. */
        c->running = 1;
        c->skips = c->late = c->unfit = 0;
        c->frames = 0;
        c->from_ms = behind;
    }
    c->to_ms = behind;
    return 1;
}

int64_t catchup_deadline(int64_t now, int64_t tick, int64_t refresh, double phase)
{
    /* The skipped frame would have gone out at its tick, or now when it came after it. */
    int64_t at = tick > now ? tick : now;
    if (refresh <= 0)
        return at;
    /* No phase read: the display lock keeps the tick within an eighth of the middle of its refresh, so the next
     * refresh begins three eighths of one after it at the earliest. */
    if (phase < 0)
        return at + refresh * 3 / 8;
    /* The display's phase then: now's and the time to it (as the display lock reads the tick's), within its refresh. */
    double then = phase + (double)(at - now) / (double)refresh;
    then -= floor(then);
    /* The rest of that refresh's visible lines: where its blank, the next refresh's turn, begins. */
    return at + (int64_t)((1.0 - then) * CATCHUP_VISIBLE * (double)refresh);
}

int64_t catchup_work(int64_t cpu, int64_t chain)
{
    /* The processor's part, then the chain's on the GPU after it (none counted when not timed, or a reading below 0). */
    return (cpu > 0 ? cpu : 0) + (chain > 0 ? chain : 0);
}

int catchup_fits(int64_t now, int64_t tick, int64_t deadline, int64_t work, int64_t refresh)
{
    /* No refresh known: no place in it to make sure of. */
    if (refresh <= 0)
        return 0;
    /* The next frame goes out when its work from now is done, its picture's on the GPU too, and not before the tick it
     * takes over. */
    int64_t out = now + (work > 0 ? work : 0);
    if (out < tick)
        out = tick;
    /* An eighth of a refresh (2 ms at 60 Hz) before that refresh's turn: room for the estimate's own error and the
     * present to be taken. */
    return out <= deadline - refresh / 8;
}

void catchup_pause(CatchUp *c)
{
    /* The readings from before the reset are no reading of after it: a window's worth again before the next decision. */
    c->n = c->at = 0;
}

void catchup_skipped(CatchUp *c)
{
    c->skips++;
    /* The frame left unshown is a frame of the game's all the same. */
    c->frames++;
    /* The readings from before it are a frame behind what the next will say: read again from the next frame. */
    c->n = c->at = 0;
}

void catchup_unfit(CatchUp *c)
{
    if (c->running)
        c->unfit++;
    /* Read again: the next try a window's worth of frames on, not at once. */
    c->n = c->at = 0;
}

void catchup_after(CatchUp *c, int in_time)
{
    if (in_time)
        return;
    /* The frame after a skip too late: the skip may have won nothing and the frame before shown twice. A rest first,
     * and none in the rest of the song after CATCHUP_LATE of them. */
    c->late++;
    c->late_song++;
    c->rest = CATCHUP_REST;
}

void jit_start(JitClock *j, int64_t frequency, int fps)
{
    memset(j, 0, sizeof *j);
    /* No clock (the client's own steps): no tick to start a frame ahead of. */
    j->period = fps > 0 && frequency > 0 ? frequency / fps : 0;
    j->frequency = frequency;
    /* The least spare from the start: a frame whose work is known gets its millisecond. */
    j->spare = (int64_t)(JIT_SPARE_MS * (double)frequency / 1000.0);
    /* The game's loading first: its frames start at once (their work is measured all the same). */
    j->settle = JIT_SETTLE;
}

void jit_frame(JitClock *j, int64_t work, int in_time, int early)
{
    if (j->period <= 0)
        return;
    /* Kept in the window, the oldest out (a negative reading is the counter's own error: none). */
    j->work[j->at] = work > 0 ? work : 0;
    j->at = (j->at + 1) % JIT_WINDOW;
    if (j->kept < JIT_WINDOW)
        j->kept++;
    if (j->settle > 0)
        j->settle--;
    /* A rest after a streak of misses counts down with every frame, started at once as they are. */
    if (j->rest > 0)
        j->rest--;
    int64_t least = (int64_t)(JIT_SPARE_MS * (double)j->frequency / 1000.0), most = j->period / 4;
    if (!in_time && early) {
        /* Started late by this clock and not done by its tick. With the spare already at its most, one more of a
         * streak: JIT_STREAK in a row mean the GPU takes longer than any spare covers, and the next JIT_REST frames
         * start at once (held, they would only be late). */
        if (j->spare >= most && ++j->streak >= JIT_STREAK) {
            j->rest = JIT_REST;
            j->streak = 0;
        }
        /* A millisecond more spare, at most a quarter of a frame, and the calm counted again (a frame started at once
         * that misses says nothing of the spare: its lateness is the work's own, which the window holds). */
        j->spare += j->frequency / 1000;
        if (j->spare > most)
            j->spare = most;
        j->calm = 0;
        return;
    }
    if (!early)
        return;
    /* Started late and in time: the streak of misses is over. */
    j->streak = 0;
    /* In time: after five seconds of it in a row, the spare goes back a tenth of a millisecond a frame. */
    if (++j->calm >= JIT_CALM && j->spare > least) {
        j->spare -= j->frequency / 10000;
        if (j->spare < least)
            j->spare = least;
    }
}

int64_t jit_work(const JitClock *j)
{
    if (j->kept <= 0)
        return 0;
    /* The slowest 1 %: the rank'th largest, rank one more than a hundredth of the frames kept (the second of 120). */
    int rank = j->kept / 100 + 1;
    /* The `rank` largest so far, in order (rank is at most 2 here: JIT_WINDOW is under 200). */
    int64_t top[2] = {-1, -1};
    for (int i = 0; i < j->kept; i++) {
        int64_t v = j->work[i];
        if (v > top[0]) {
            top[1] = top[0];
            top[0] = v;
        } else if (v > top[1]) {
            top[1] = v;
        }
    }
    return top[rank > 1 ? 1 : 0] > 0 ? top[rank > 1 ? 1 : 0] : 0;
}

int strobe_refreshes(int hz)
{
    /* The nearest whole multiple of 60, and how far the rate is from it. */
    int n = (hz + 30) / 60, off = hz - n * 60;
    /* From 120 up and within 1 Hz of it (a rate given whole, 239 for 239.76); anything else shows frames whole. */
    return hz > 0 && n >= 2 && off >= -1 && off <= 1 ? n : 0;
}

int refresh_advice(int current, int highest, int signal)
{
    /* Nothing known of what programs are given: nothing to say. */
    if (current <= 0)
        return REFRESH_AS_IS;
    /* The monitor carries more refreshes than programs are given (2 Hz over: 119.88 is given as 119): dynamic. */
    if (signal > current + 1)
        return REFRESH_DYNAMIC;
    /* A faster mode at this size that is not chosen. */
    if (highest > current + 1)
        return REFRESH_SET_LOWER;
    return REFRESH_AS_IS;
}

int refresh_offered(int current, int highest)
{
    /* The highest at this size when it is known (the row is never hidden by a setting of Windows'), else the current. */
    return highest > current ? highest : current;
}

int display_follows(int refreshes_a_frame, long steps, long one_steps)
{
    /* A fixed rate of two or more refreshes a frame, two seconds' worth of single presents to judge, and nine in ten
     * of them a refresh after the one before: the display waits for the frames. */
    return refreshes_a_frame >= 2 && steps >= 60 && one_steps * 10 >= steps * 9;
}

int64_t jit_lead(const JitClock *j, int64_t slack)
{
    /* No clock, the loading, a rest after a streak of misses, or no frame measured yet: the next frame starts at
     * once. */
    if (j->period <= 0 || j->settle > 0 || j->rest > 0 || j->kept <= 0)
        return 0;
    /* Its work, the spare, and what may still move its tick earlier (never less than nothing). */
    return jit_work(j) + j->spare + (slack > 0 ? slack : 0);
}

void guard_start(Guard *g)
{
    g->seen = g->late = g->bad = 0;
    g->window_ms = 0;
    /* The game's first 10 s load its screens, a stall of its own whatever the chain costs: not counted. */
    g->settle = GUARD_FIRST_MS * GAME_FPS / 1000;
    g->settle_ms = GUARD_FIRST_MS;
    g->rate = 0;
    g->chain_ms = -1;
}

/* Windows of frames, each late by the chain's doing or not; `most_alone`: only when the chain is much of the frame. */
static int guard_judge(Guard *g, double frame_ms, double chain_ms, double rate, int most_alone)
{
    /* The rate the frame ran at: the native rate's in a song, 60 elsewhere (and when none is given). */
    if (!(rate >= GAME_FPS))
        rate = GAME_FPS;
    /* A frame at another rate (a song began or ended): its windows start again, judged by its own budget. */
    if (rate != g->rate) {
        g->rate = rate;
        g->seen = g->late = g->bad = 0;
        g->window_ms = 0;
    }
    /* The chain's time, smoothed over a few frames (one slow reading is not the chain's cost). */
    if (chain_ms >= 0)
        g->chain_ms = g->chain_ms < 0 ? chain_ms : g->chain_ms * 0.75 + chain_ms * 0.25;
    if (g->settle > 0) {
        /* By the time too: 600 frames of 80 ms would be 48 s. */
        g->settle--;
        g->settle_ms -= frame_ms;
        if (g->settle_ms <= 0)
            g->settle = 0;
        return 0;
    }
    /* With no reading of the chain's time there is nothing to say it is the chain. */
    if (g->chain_ms < 0)
        return 0;
    /* A frame of the rate it ran at, with 1 ms to spare: 17.67 ms at 60, 5.17 at 240. */
    const double budget = 1000.0 / rate + 1.0;
    /* Late, and in time without the chain, or the chain much of it: the chain's doing (a load or a stall of the game's
     * own is not). The second is the card that is too slow for the game alone: more than its pixels are the last thing it
     * should draw. Two for each are half of the game's drawing, and so never half of the frame: two fifths are enough. */
    if (frame_ms > budget && ((!most_alone && frame_ms - g->chain_ms <= budget) || g->chain_ms >= GUARD_MUCH * frame_ms))
        g->late++;
    /* A second's frames a window: 60 at 60, 240 at 240 (rounded for an exact rate: 120 at 119.88). Frames as late as 12 a
     * second fill one for 5 to 20 s: it ends after two seconds with no fewer than GUARD_FEW of them. */
    int window = (int)(GUARD_WINDOW * rate / GAME_FPS + 0.5);
    g->window_ms += frame_ms;
    if (++g->seen < window && !(g->window_ms >= GUARD_WINDOW_MS && g->seen >= GUARD_FEW))
        return 0;
    /* Two late windows in a row (half their frames or more): the chain's cost holds, not a moment's. */
    g->bad = g->late * GUARD_WINDOW >= GUARD_NEED * g->seen ? g->bad + 1 : 0;
    int step = g->bad >= 2;
    /* A new window either way; after a step, its readings settle first (the GPU time is read four frames late). */
    g->seen = g->late = 0;
    g->window_ms = 0;
    if (step) {
        g->bad = 0;
        g->settle = 8;
        g->settle_ms = GUARD_FIRST_MS;
        g->chain_ms = -1;
    }
    return step;
}

int guard_frame(Guard *g, double frame_ms, double chain_ms, double rate)
{
    return guard_judge(g, frame_ms, chain_ms, rate, 0);
}

int guard_frame_shown(Guard *g, double frame_ms, double chain_ms, double drawn_ms, int presents, double rate)
{
    if (presents <= 1)
        return guard_frame(g, frame_ms, chain_ms, rate);
    /* Shown over sub-frames: the frame's lateness is mostly the sub-frames' wait. Neither judged nor counted, but for a
     * supersampling that is the most of the frame. */
    return drawn_ms > 0 ? guard_judge(g, frame_ms, drawn_ms, rate, 1) : 0;
}

int hold_keys(uint8_t keys[256], int card_open, int waiting)
{
    /* The keys and buttons a player answers the layer with. */
    static const unsigned answer[] = {K_LBUTTON, K_RBUTTON, K_TAB,  K_RETURN, K_ESCAPE,
                                      K_SPACE,   K_LEFT,    K_UP,   K_RIGHT,  K_DOWN};
    const int count = (int)(sizeof answer / sizeof answer[0]);
    if (card_open) {
        /* The menu or the question is up: the game sees nothing pressed (it goes on, untouched), and once it
         * closes the answer's keys must be let go before the game sees them again. */
        memset(keys, 0, 256);
        return 1;
    }
    /* Esc never reaches the game: its own Esc ends it at once, with no question (a stray key would end a song), a quit
     * by a key as Alt+F4 would be; only the bar's X quits, after asking. */
    keys[K_ESCAPE] = 0;
    if (!waiting)
        return 0;
    int still = 0;
    for (int i = 0; i < count; i++) {
        /* The high bit of a key's byte says it is down. */
        if (keys[answer[i]] & 0x80) {
            still = 1;
            keys[answer[i]] = 0;
        }
    }
    /* Every one of them up: the game has its keys back. */
    return still;
}

/* The words: the buttons in the game's capitals (it writes its own so: NO ID CARD), Korean as it is written. */
static const char *const MENU_EN[] = {"BACK TO THE GAME", "SHOW FPS", "SOUND", "QUIT THE GAME"};
static const char *const MENU_KO[] = {"게임으로 돌아가기", "FPS 표시", "사운드", "게임 끝내기"};
/* The sound panel's columns: the three volumes in the launcher's Sound page's words (i18n.py sound.master, sound.music,
 * sound.keys: Master, Music, Keys), then the bands by their middles. */
static const char *const SOUND_EN[] = {"MASTER", "MUSIC", "KEYS", "60", "250", "1K", "4K", "12K"};
static const char *const SOUND_KO[] = {"전체", "음악", "키음", "60", "250", "1K", "4K", "12K"};
static const char *const QUIT_EN[] = {"KEEP PLAYING", "QUIT THE GAME"};
static const char *const QUIT_KO[] = {"계속하기", "게임 끝내기"};

int card_count(const Card *c)
{
    return c->open == CARD_MENU ? 4 : c->open == CARD_QUIT ? 2 : c->open == CARD_SOUND ? 8 : 0;
}

/* The answer that quits: the last one, in both cards. */
static int quit_index(const Card *c)
{
    return card_count(c) - 1;
}

const char *card_label(const Card *c, int i, int *danger)
{
    /* The quitting answer in the menu and the question; nothing in the sound panel quits. */
    if (danger)
        *danger = c->open != CARD_SOUND && i == quit_index(c);
    if (i < 0 || i >= card_count(c))
        return "";
    if (c->open == CARD_SOUND)
        return c->korean ? SOUND_KO[i] : SOUND_EN[i];
    if (c->open == CARD_MENU)
        return c->korean ? MENU_KO[i] : MENU_EN[i];
    return c->korean ? QUIT_KO[i] : QUIT_EN[i];
}

const char *card_state(const Card *c, int i)
{
    /* A sound column's value: a volume in percent, a band's gain signed (0 flat). Room for every column at once. */
    if (c->open == CARD_SOUND && i >= SOUND_EQ0 && i < 8 && (c->sound_off & (1u << (i - SOUND_EQ0))))
        /* A band left off at the sound's rate (12 kHz at 22050 Hz or less): said off, whatever its value. */
        return c->korean ? "끔" : "OFF";
    if (c->open == CARD_SOUND && i >= 0 && i < 8) {
        static char words[8][8];
        snprintf(words[i], sizeof words[i], i < SOUND_EQ0 || !c->sound[i] ? "%d" : "%+d", c->sound[i]);
        return words[i];
    }
    if (c->open != CARD_MENU)
        return NULL;
    /* Sound opens a panel of its own: a › at its row's right says so, where a list's way on stands. */
    if (i == 2)
        return "\xe2\x80\xba";
    /* Show FPS says what it is now, at its row's right, as a switch does. */
    if (i != 1)
        return NULL;
    return c->fps ? (c->korean ? "켬" : "ON") : (c->korean ? "끔" : "OFF");
}

const char *card_title(const Card *c)
{
    /* The menu is a list under its chip, with no title; the X asks before anything ends. Titles are sentences, as
     * the game's own ("Data authentication failed"). */
    if (c->open == CARD_SOUND)
        return c->korean ? "사운드" : "Sound";
    if (c->open != CARD_QUIT)
        return NULL;
    return c->korean ? "게임을 끝낼까요?" : "Quit the game?";
}

const char *card_line(const Card *c)
{
    /* What quitting loses, plainly: the game sends a play's results when the play ends, so a play cut short (its
     * stages so far and the song in progress) is not kept. Said only while a song plays, where it is true: on the
     * game's menus no play may be going on. */
    if (c->open != CARD_QUIT || !c->song)
        return NULL;
    return c->korean ? "진행 중인 플레이는 기록되지 않습니다." : "This play will not be recorded.";
}

void card_open(Card *c, int what)
{
    c->open = what;
    /* The first answer goes on with the game: Enter at once never ends a song. */
    c->focus = 0;
}

int sound_step(int which)
{
    return which < SOUND_EQ0 ? 5 : 1;
}

int card_key(Card *c, unsigned vk)
{
    int n = card_count(c);
    if (!n)
        return ACT_NONE;
    if (c->open == CARD_SOUND) {
        /* The panel's columns side by side: Left and Right (and Tab) go along them, Up and Down move the value the
         * ring is on (the layer moves it by sound_step), Enter goes back to the game; Esc back to the menu it came
         * from, its ring on Sound (as the panel's title tab does). */
        if (vk == K_UP || vk == K_DOWN) {
            c->step = vk == K_UP ? 1 : -1;
            return ACT_SOUND;
        }
        if (vk == K_RETURN || vk == K_SPACE) {
            c->open = CARD_NONE;
            return ACT_CLOSE;
        }
        if (vk == K_ESCAPE) {
            c->open = CARD_MENU;
            c->focus = 2;
            return ACT_SOUND_BACK;
        }
    }
    if (vk == K_LEFT || vk == K_UP) {
        /* Round the answers, as a list does. */
        c->focus = (c->focus + n - 1) % n;
        return ACT_REDRAW;
    }
    if (vk == K_RIGHT || vk == K_DOWN || vk == K_TAB) {
        c->focus = (c->focus + 1) % n;
        return ACT_REDRAW;
    }
    if (vk == K_RETURN || vk == K_SPACE)
        return card_choose(c, c->focus);
    if (vk == K_ESCAPE) {
        /* Esc closes: back to the game. */
        c->open = CARD_NONE;
        return ACT_CLOSE;
    }
    /* Any other key waits while the card is open. */
    return ACT_NONE;
}

int card_choose(Card *c, int i)
{
    if (i < 0 || i >= card_count(c))
        return ACT_NONE;
    /* A sound column chosen (a click on it): its value is set where it was pressed (the layer), the panel stays. */
    if (c->open == CARD_SOUND)
        return ACT_NONE;
    if (c->open == CARD_MENU && i == 1) {
        /* Show FPS: turned over, the menu stays (its row now says the other state). */
        c->fps = !c->fps;
        return ACT_FPS;
    }
    if (c->open == CARD_MENU && i == 2) {
        /* Sound: the sound panel in the menu's place, its ring on the master volume. */
        c->open = CARD_SOUND;
        c->focus = 0;
        return ACT_SOUND_OPEN;
    }
    if (i == quit_index(c)) {
        /* Quit the game: in the question it is the answer; in the menu the player already went looking for it. */
        c->open = CARD_NONE;
        return ACT_QUIT;
    }
    /* The first answer: back to the game. */
    c->open = CARD_NONE;
    return ACT_CLOSE;
}

/* The smallest unit at the display's scaling (ui_unit_floor): UI_UNIT_MIN at 96 dpi. */
static float g_unit_min = UI_UNIT_MIN;

void ui_unit_floor(int dpi)
{
    /* As much larger as Windows' scaling makes the pointer (layer.c sizes its dart 32 pixels at 96 dpi the same way),
     * so the chips of a small window stay a mouse's size at 150 % and 200 % as at 100 %; under 100 % they stay as at
     * 100 %. */
    g_unit_min = dpi > 96 ? UI_UNIT_MIN * (float)dpi / 96.0f : UI_UNIT_MIN;
}

float ui_unit(int area_h)
{
    /* The game's own 768 lines to the area's: smaller with the game in a small window, down to the smallest unit (the
     * bar no taller than the game's own top band there, its chips still a mouse's size). */
    float u = (float)area_h / (float)GAME_H;
    return u < g_unit_min ? g_unit_min : u;
}

/* The measures, in game pixels (multiplied by the unit). The bar is as tall as the game's own top bar in a song (its
 * band ends at line 69 of 768, measured: SKIP or GUIDE ON, the score, the groove meter's label), so it covers that
 * band whole and no more. Its chips are the launcher's buttons (34 tall, their ends leaning as its buttons' do), 50
 * wide, in the bar's middle: the window's three 6 apart with the X 12 from the right edge, the menu's 16 further left.
 * The question is 300 wide (the game's panels hold 16 pixel lines in 627; this one holds one line and two answers),
 * its right edge under the X's; the menu as wide as the chips' row, from its own chip's left edge to the X's right
 * edge (228), so the notice at the top centre never reaches it. Both hang from the bar's foot, sheets the bar lets
 * down (they slide out from under it: logic.h's slides). The question is at most 114 tall, so with its shadow it ends
 * above a quarter of the game's height (line 192 of 768); the menu and the sound panel are 144, so they end by line 222,
 * over a song held still while they are open. What they hold stands 10 or more from their frames and from the title tab:
 * an edge beside another is never nearer. The title tab keeps the game's slope: each end leans in 30 pixels over 37. */
#define BAR_H 70.0f
#define CHIP_W 50.0f
#define CHIP_H 34.0f
#define CHIP_GAP 6.0f
#define MENU_GAP 16.0f
#define EDGE 12.0f
#define QUIT_W 300.0f
/* The chips' row from the menu's chip's left edge to the X's right edge: four chips, the window's three 6 apart and the
 * menu's 16 further left. */
#define CHIPS_ROW_W (4 * CHIP_W + 2 * CHIP_GAP + MENU_GAP)
#define TAB_H 28.0f
/* The room round what a sheet holds: at its sides, and under the question's answers. */
#define PAD 16.0f
#define ANSWER_H 32.0f
#define ANSWER_GAP 12.0f
/* The menu's rows: a finger's size (44 pixels at 1080 lines: 32 game pixels a row, its press taken over the whole of
 * it), the chosen row's plate 28 tall in it, 10 from the menu's frame all round (the first row's from the bar's foot,
 * the last one's from the menu's). */
#define ROW_PITCH 32.0f
#define ROW_H 28.0f
#define MENU_PAD 10.0f
/* The sound panel, its right edge under the X's; 12 under its title tab (the way back to the menu, a finger's size with
 * the room under it), 14 from its sides and its foot, eight columns: the three volumes 62 wide (MASTER, the widest name,
 * with room on both sides inside the keys' ring), 16 further the five bands 32 (a finger's width at 1080 lines). A column
 * holds its value, a track 44 tall and its name, each clear of the others with the knob at either end of the track, all
 * inside the ring. The measures down a column from its top: the ring 2, the value's middle at 12 (its capitals 8 to 16),
 * the track 22 to 66 (the knob 4 over each end), the name's middle at 77 (Korean's 72 to 82), the ring from 88. */
#define SOUND_SIDE 14.0f
#define SOUND_VOLUME_W 62.0f
#define SOUND_GROUP_GAP 16.0f
#define SOUND_BAND_W 32.0f
#define SOUND_W 390.0f /* 2 sides, 3 volumes, the gap, 5 bands */
#define SOUND_TOP 12.0f
#define SOUND_COLUMN_H 90.0f
#define SOUND_VALUE_MID 12.0f
#define SOUND_NAME_MID 77.0f
#define SOUND_TRACK_TOP 22.0f
#define SOUND_TRACK_H 44.0f
#define SOUND_KNOB_HALF 4.0f

void ui_layout(const Card *c, int area_w, int area_h, UiLayout *l)
{
    memset(l, 0, sizeof *l);
    float u = ui_unit(area_h), w = (float)area_w;
    l->u = u;
    /* The bar across the whole top; its height the game's own top bar's. */
    l->bar = (Box){0, 0, w, BAR_H * u};
    /* The product's mark at the left, the launcher's picture of it (cut to what it draws) 46 of the bar's 70 lines
     * tall, in its middle: DMT3's capitals then 23 lines, as the mark set at 34 was. */
    l->px_name = 34 * u;
    l->name_h = 46 * u;
    l->name_x = 20 * u;
    l->name_y = BAR_H * u / 2;
    /* The X at the right edge, minimise and full screen left of it, the menu's chip a little apart: all in the bar's
     * middle. */
    float top = (BAR_H - CHIP_H) / 2 * u;
    l->chip[CHIP_X] = (Box){w - (EDGE + CHIP_W) * u, top, CHIP_W * u, CHIP_H * u};
    l->chip[CHIP_FULL] = (Box){l->chip[CHIP_X].x - (CHIP_GAP + CHIP_W) * u, top, CHIP_W * u, CHIP_H * u};
    l->chip[CHIP_MIN] = (Box){l->chip[CHIP_FULL].x - (CHIP_GAP + CHIP_W) * u, top, CHIP_W * u, CHIP_H * u};
    l->chip[CHIP_MENU] = (Box){l->chip[CHIP_MIN].x - (MENU_GAP + CHIP_W) * u, top, CHIP_W * u, CHIP_H * u};
    /* Type sizes: the title as the game's tab writes (1.2 times its lines), the line as its messages, the answers as its
     * buttons. */
    l->px_title = 17 * u;
    l->px_line = 15 * u;
    l->px_button = 13 * u;
    /* The sound panel's values and names, as the game's small labels. */
    l->px_small = 11 * u;
    l->count = card_count(c);
    if (c->open == CARD_QUIT) {
        /* The question under the X, its right edge on the X's, its top on the bar's foot. */
        float pw = QUIT_W * u;
        l->panel = (Box){l->chip[CHIP_X].x + l->chip[CHIP_X].w - pw, BAR_H * u, pw, 0};
        /* The tab hangs from the panel's top edge across most of it, narrowing down with the game's slope. */
        l->tab = (Box){l->panel.x + 28 * u, l->panel.y, pw - 56 * u, TAB_H * u};
        /* The one line under the tab while a song plays; with none, the answers come up into its place. */
        float below = card_line(c) ? 38.0f : PAD;
        l->line_y = card_line(c) ? l->panel.y + (TAB_H + 20) * u : 0.0f;
        /* The two answers side by side, Keep playing first (left), as the keys go. */
        float aw = (QUIT_W - 2 * PAD - ANSWER_GAP) / 2 * u, ay = l->panel.y + (TAB_H + below) * u;
        for (int i = 0; i < l->count && i < 2; i++)
            l->rows[i] = (Box){l->panel.x + PAD * u + (float)i * (aw + ANSWER_GAP * u), ay, aw, ANSWER_H * u};
        l->panel.h = (TAB_H + below + ANSWER_H + PAD) * u;
    } else if (c->open == CARD_MENU) {
        /* The menu under its chip and the chips beside it: from the chip's left edge to the X's right edge, its top on
         * the bar's foot, its rows one under the other, each a finger's size. A row's press is taken over its whole
         * share of the menu (its gaps, the sides and the room at the menu's ends included: a press anywhere in it is the
         * nearest row's), its plate drawn 2 in from its share's top and foot and MENU_PAD from the frame. */
        float pw = CHIPS_ROW_W * u, part = (ROW_PITCH - ROW_H) / 2;
        l->panel = (Box){l->chip[CHIP_MENU].x, BAR_H * u, pw, (2 * MENU_PAD + (float)l->count * ROW_PITCH - 2 * part) * u};
        for (int i = 0; i < l->count && i < 8; i++) {
            float y = l->panel.y + (MENU_PAD - part + (float)i * ROW_PITCH) * u, foot = y + ROW_PITCH * u;
            l->rows[i] = (Box){l->panel.x + MENU_PAD * u, y + part * u, pw - 2 * MENU_PAD * u, ROW_H * u};
            /* The first row's share from the menu's top, the last one's to its foot. */
            if (i == 0)
                y = l->panel.y;
            if (i == l->count - 1)
                foot = l->panel.y + l->panel.h;
            l->hit[i] = (Box){l->panel.x, y, pw, foot - y};
        }
    } else if (c->open == CARD_SOUND) {
        /* Under the X as the question, its title tab hanging from its top (the way back to the menu, with the room
         * under it), its eight columns side by side: the three volumes wider (their names), the five bands. */
        float pw = SOUND_W * u;
        l->panel = (Box){l->chip[CHIP_X].x + l->chip[CHIP_X].w - pw, BAR_H * u, pw, 0};
        l->tab = (Box){l->panel.x + 28 * u, l->panel.y, pw - 56 * u, TAB_H * u};
        float top = l->panel.y + (TAB_H + SOUND_TOP) * u;
        l->back = (Box){l->tab.x, l->panel.y, l->tab.w, top - l->panel.y};
        float x = l->panel.x + SOUND_SIDE * u;
        for (int i = 0; i < 8; i++) {
            /* The bands a little apart from the volumes. */
            if (i == SOUND_EQ0)
                x += SOUND_GROUP_GAP * u;
            /* A column: its value, its track down its middle, its name; the whole column takes a press (the track
             * moves the value, the rest only chooses the column: ui_sound_zone). */
            float cw = (i < SOUND_EQ0 ? SOUND_VOLUME_W : SOUND_BAND_W) * u;
            l->rows[i] = (Box){x, top, cw, SOUND_COLUMN_H * u};
            l->hit[i] = l->rows[i];
            l->track[i] = (Box){x + cw / 2 - 5 * u, top + SOUND_TRACK_TOP * u, 10 * u, SOUND_TRACK_H * u};
            x += cw;
        }
        /* The value's and the name's middles down a column (the measures above). */
        l->sound_value_y = top + SOUND_VALUE_MID * u;
        l->sound_name_y = top + SOUND_NAME_MID * u;
        l->panel.h = (TAB_H + SOUND_TOP + SOUND_COLUMN_H + SOUND_SIDE) * u;
    }
    /* The question's answers take a press where they are drawn. */
    if (c->open == CARD_QUIT)
        for (int i = 0; i < l->count && i < 8; i++)
            l->hit[i] = l->rows[i];
}

/* A sound value's range: a volume 0 to 100, a band -12 to 12. */
static void sound_range(int i, int *low, int *high)
{
    *low = i < SOUND_EQ0 ? 0 : -EQ_MAX_DB;
    *high = i < SOUND_EQ0 ? 100 : EQ_MAX_DB;
}

/* A sound value held to its range and to its column's steps (a volume's 5 %, a band's 1 dB). */
static int sound_snap(int i, double v)
{
    int low = i < SOUND_EQ0 ? 0 : -EQ_MAX_DB, high = i < SOUND_EQ0 ? 100 : EQ_MAX_DB, step = sound_step(i);
    long n = lround(v / step) * step;
    return n < low ? low : n > high ? high : (int)n;
}

int ui_sound_zone(const UiLayout *l, int i, float y)
{
    if (i < 0 || i >= 8 || l->track[i].h <= 0)
        return SOUND_ZONE_CHOOSE;
    /* The track with the knob's half over each end: the knob at 100 % or -12 dB is still on it. */
    float r = SOUND_KNOB_HALF * l->u;
    return y >= l->track[i].y - r && y <= l->track[i].y + l->track[i].h + r ? SOUND_ZONE_TRACK : SOUND_ZONE_CHOOSE;
}

int ui_sound_tap(const UiLayout *l, int i, int value, float y)
{
    /* On the knob (its half height either side of its middle): nothing; above it a step up, below a step down. */
    float mid = ui_sound_y(l, i, value), r = SOUND_KNOB_HALF * l->u;
    return y < mid - r ? 1 : y > mid + r ? -1 : 0;
}

int ui_sound_dragging(const UiLayout *l, float press_y, float y)
{
    /* Six game pixels (8 at 1080 lines): further than a finger's tap wanders, less than three volume steps. */
    return fabsf(y - press_y) >= 6.0f * l->u;
}

int ui_sound_drag(const UiLayout *l, int i, int value_at_press, float press_y, float y)
{
    if (i < 0 || i >= 8 || l->track[i].h <= 0)
        return value_at_press;
    int low, high;
    sound_range(i, &low, &high);
    /* The drawn length on the track's own scale, upwards the higher, from the value the press found. */
    double moved = (double)(press_y - y) / (double)l->track[i].h * (double)(high - low);
    return sound_snap(i, (double)value_at_press + moved);
}

int wheel_notches(int *rest, int delta)
{
    /* Whole notches towards zero; what is left keeps its sign (a turn back takes it back first). */
    *rest += delta;
    int n = *rest / 120;
    *rest -= n * 120;
    return n;
}

int ui_repeat_press(double since_open_ms, float dx, float dy, double double_ms, float double_w, float double_h)
{
    /* Windows' own double-click: within its time and its rectangle round the first press (its width and height). */
    return since_open_ms >= 0 && since_open_ms <= double_ms && fabsf(dx) <= double_w / 2 && fabsf(dy) <= double_h / 2;
}

int resume_digit(double since_ms)
{
    /* Three equal steps of RESUME_MS: 3, 2, 1, then over. */
    if (since_ms >= RESUME_MS)
        return 0;
    if (since_ms < 0)
        return 3;
    return 3 - (int)(since_ms / (RESUME_MS / 3.0));
}

Box resume_box(int area_w, int area_h)
{
    /* The game's message box, small: 120 x 84 game pixels in the middle of the game area. */
    float u = ui_unit(area_h);
    Box b = {0, 0, 120 * u, 84 * u};
    b.x = ((float)area_w - b.w) / 2;
    b.y = ((float)area_h - b.h) / 2;
    return b;
}

const char *quit_words(int korean)
{
    /* The product's words for it (the menu's QUIT THE GAME, the question's Quit the game?), going on. */
    return korean ? "게임을 끝내는 중…" : "Quitting the game…";
}

int ui_sound_value_at(const UiLayout *l, int i, float y)
{
    if (i < 0 || i >= 8 || l->track[i].h <= 0)
        return 0;
    int low, high;
    sound_range(i, &low, &high);
    /* The track's top the highest, its foot the lowest; beyond either end, that end. */
    float t = (l->track[i].y + l->track[i].h - y) / l->track[i].h;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    int v = (int)lroundf((float)low + t * (float)(high - low));
    /* A volume in whole steps of its own (5 %), so a finger lands on the values the keys reach. */
    if (i < SOUND_EQ0)
        v = (v + 2) / 5 * 5;
    return v;
}

float ui_sound_y(const UiLayout *l, int i, int value)
{
    int low, high;
    sound_range(i, &low, &high);
    float t = (float)(value - low) / (float)(high - low);
    return l->track[i].y + l->track[i].h * (1.0f - t);
}

/* Inside a box. */
static int inside(const Box *b, float x, float y)
{
    return x >= b->x && x < b->x + b->w && y >= b->y && y < b->y + b->h;
}

int ui_hit(const UiLayout *l, float x, float y)
{
    /* The answers first (they are inside the panel: each where it takes a press), the sound panel's way back, then the
     * panel, then the chips, then the rest of the bar. */
    for (int i = 0; i < l->count && i < 8; i++)
        if (inside(&l->hit[i], x, y))
            return i;
    if (l->back.w > 0 && inside(&l->back, x, y))
        return HIT_BACK;
    if (l->panel.w > 0 && inside(&l->panel, x, y))
        return HIT_PANEL;
    /* A chip is easier to hit with a little room round it (half the gap between the window's chips). */
    static const int hits[CHIPS] = {HIT_MENU, HIT_MIN, HIT_FULL, HIT_X};
    for (int i = 0; i < CHIPS; i++) {
        Box b = l->chip[i];
        float r = CHIP_GAP / 2 * l->u;
        Box near = {b.x - r, b.y - r, b.w + 2 * r, b.h + 2 * r};
        if (inside(&near, x, y))
            return hits[i];
    }
    if (inside(&l->bar, x, y))
        return HIT_BAR;
    return HIT_NONE;
}

int ui_press_aim(const UiLayout *l, float x, float y)
{
    /* The bar alone, in place: no panel, nothing moved. */
    UiLayout bar = *l;
    bar.count = 0;
    bar.panel.w = 0;
    bar.back.w = 0;
    int hit = ui_hit_moved(&bar, x, y, 0, 0);
    return ui_hit_chip(hit) >= 0 ? hit : HIT_NONE;
}

int ui_hit_settling(const UiLayout *l, float x, float y, float bar_dy, float panel_dy, int coming)
{
    int hit = ui_hit_moved(l, x, y, bar_dy, panel_dy);
    /* Coming down: nothing of the layer's where it is drawn now (or the bar's band alone), but a chip's final place
     * under the press: the chip the player aimed at. */
    if (coming && bar_dy < 0 && (hit == HIT_NONE || hit == HIT_BAR)) {
        int aim = ui_press_aim(l, x, y);
        if (aim != HIT_NONE)
            return aim;
    }
    return hit;
}

int ui_hit_chip(int hit)
{
    /* The chips' hits back to their places in the bar. */
    return hit == HIT_MENU ? CHIP_MENU : hit == HIT_MIN ? CHIP_MIN : hit == HIT_FULL ? CHIP_FULL : hit == HIT_X ? CHIP_X : -1;
}

int ui_at_top_edge(float y, int area_h)
{
    /* The top two lines of a 768-line game (3 at 1080 lines): where a mouse stops against the screen's edge, above
     * every control of the game's (its top bar's buttons start 8 lines down). */
    return y <= 2.0f * ui_unit(area_h);
}

int ui_swipe_down(float start_y, float y, int area_h)
{
    float u = ui_unit(area_h);
    /* Begun within the top 4 lines (a finger cannot land on the very edge) and drawn down 24 lines or more. */
    return start_y <= 4.0f * u && y - start_y >= 24.0f * u;
}

/* The mark, the bar's handle (OpenDMTQ's word for its own): a rail along the top edge 72 game pixels wide, and a tab
 * hanging from its middle, 32 wide at its top and leaning in with the game's tab slope, 9 deep (12 with the pointer on
 * it). The game's top centre holds the groove meter in a song, whose chrome rim takes its top 12 lines and its gauge
 * the lines from 14 down (measured on its screens): the handle stays on the rim, never over the gauge. */
#define MARK_W 72.0f
#define MARK_H 9.0f
#define MARK_LIT_H 12.0f
#define MARK_NEAR 10.0f

Box ui_mark_box(int area_w, int area_h, int lit)
{
    float u = ui_unit(area_h);
    Box b;
    /* In the middle of the top edge: the rail's width, the tab's depth. */
    b.w = MARK_W * u;
    b.h = (lit ? MARK_LIT_H : MARK_H) * u;
    b.x = ((float)area_w - b.w) / 2;
    b.y = 0;
    return b;
}

int ui_on_mark(float x, float y, int area_w, int area_h)
{
    float u = ui_unit(area_h);
    /* The lit mark's box with room round it: a pointer resting near enough is on it (it is small to aim at). */
    Box b = ui_mark_box(area_w, area_h, 1);
    float r = MARK_NEAR * u;
    Box near = {b.x - r, b.y - r, b.w + 2 * r, b.h + 2 * r};
    return inside(&near, x, y);
}

void gate_start(RevealGate *g)
{
    /* No press yet: the game has been quiet for as long as can be. */
    g->pressed_at = -1e12;
    g->down = 0;
    g->armed = 0;
    g->rest_at = 0;
}

void gate_press(RevealGate *g, double now, int down)
{
    /* The game is played: the time of it, whether a button stays down, and no rest from before. */
    g->pressed_at = now;
    g->down = down;
    g->armed = 0;
}

void gate_move(RevealGate *g, double now, int at_place, int button_down)
{
    /* Held down, or away from the edge and the mark: no rest. */
    if (button_down || !at_place) {
        g->armed = 0;
        return;
    }
    /* Come to the place: its rest starts now (a move within the place keeps the rest it has). */
    if (!g->armed) {
        g->armed = 1;
        g->rest_at = now;
    }
}

int gate_due(RevealGate *g, double now, int still_there)
{
    if (!g->armed)
        return 0;
    /* Gone from the place, or a button down on the game: the rest is over. */
    if (!still_there || g->down) {
        g->armed = 0;
        return 0;
    }
    /* Not long enough there yet, or the game played too lately: the rest waits (it may still come). */
    if (now - g->rest_at < REVEAL_REST_MS || now - g->pressed_at < REVEAL_QUIET_MS)
        return 0;
    /* The bar comes; the rest is used up. */
    g->armed = 0;
    return 1;
}

int gate_quiet(const RevealGate *g, double now)
{
    /* Nothing down, and the last press or release long enough ago. */
    return !g->down && now - g->pressed_at >= REVEAL_QUIET_MS;
}

void gate_stall(RevealGate *g, double now, double gap)
{
    /* Where the pause began: what came before it moves on by the pause, what the game heard within it stays. */
    double from = now - gap;
    /* The last press or release before the pause: its quiet counts the game's running time only. */
    if (g->pressed_at < from)
        g->pressed_at += gap;
    /* A rest begun before the pause: it has lasted only while the game ran. */
    if (g->armed && g->rest_at < from)
        g->rest_at += gap;
}

int mark_press_begin(MarkPress *m, double now, int on_mark, int quiet, int song, float y)
{
    /* The overlay's only on the handle, after the game's quiet, and outside a song (there every press is play). */
    m->on = on_mark && quiet && !song;
    /* A new press: nothing brought yet, still on the handle, its time and place for the hold and the draw down. */
    m->fired = 0;
    m->off = 0;
    m->at = now;
    m->y0 = y;
    return m->on;
}

int mark_press_move(MarkPress *m, int on_mark, float y, int area_h)
{
    /* No press of the handle's, or one that brought the bar already. */
    if (!m->on || m->fired)
        return 0;
    /* Drawn down from the handle as far as a swipe from the top edge goes (ui_swipe_down): the bar, even when the
     * finger left the handle's box on its way down (it is small: a draw down soon leaves it). */
    if (y - m->y0 >= 24.0f * ui_unit(area_h)) {
        m->fired = 1;
        return 1;
    }
    /* Off the handle: the player changed their mind; it stays off even when it comes back. */
    if (!on_mark)
        m->off = 1;
    return 0;
}

int mark_press_due(MarkPress *m, double now)
{
    /* Held on the handle long enough, once. */
    if (!m->on || m->fired || m->off || now - m->at < MARK_HOLD_MS)
        return 0;
    m->fired = 1;
    return 1;
}

int mark_press_end(MarkPress *m, int on_mark)
{
    /* A tap: let go on the handle, never off it, before its hold brought the bar. */
    int tap = m->on && !m->fired && !m->off && on_mark;
    /* The press is over: the next one starts again. */
    m->on = 0;
    return tap;
}

void bar_clock_start(BarClock *b)
{
    /* Not shown, never brought. */
    b->since = b->stay = b->reveal_until = 0;
    b->by_touch = 0;
    b->parked = 0;
}

void bar_clock_rest(BarClock *b, double now)
{
    /* A finger's bar keeps its four seconds: the pointer it leaves behind is no mouse on it. */
    if (b->by_touch && now < b->since + b->stay)
        return;
    b->by_touch = 0;
    b->since = now;
    b->stay = BAR_STAY_MS;
}

void bar_clock_touch(BarClock *b, double now)
{
    /* Whole for a finger's time, whatever the pointer it leaves does. */
    b->by_touch = 1;
    b->since = now;
    b->stay = BAR_TOUCH_MS;
}

void bar_clock_reveal(BarClock *b, double now)
{
    /* By itself: whole until then whatever the pointer does (the pointer on it may keep it longer after, once it has
     * moved: where it was when the bar came is no player's doing). */
    b->reveal_until = now + BAR_REVEAL_MS;
    b->parked = 1;
}

void bar_clock_hide(BarClock *b)
{
    /* Its times over: it fades out from now. */
    bar_clock_start(b);
}

void bar_clock_moved(BarClock *b)
{
    /* A real move of the mouse: a finger's bar keeps no longer, and a parked pointer is a pointer again. */
    b->by_touch = 0;
    b->parked = 0;
}

int bar_clock_pointer_counts(const BarClock *b)
{
    /* Neither the pointer a finger leaves nor one that has not moved since the bar came by itself. */
    return !b->by_touch && !b->parked;
}

int bar_look_due(double *last, double now)
{
    /* A tenth of a second since the last look (or the clock went back): look now. */
    if (now - *last >= BAR_LOOK_MS || now < *last) {
        *last = now;
        return 1;
    }
    return 0;
}

int bar_clock_whole(const BarClock *b, double now)
{
    /* The later of its stay after the pointer and a showing by itself. */
    double until = b->since + b->stay > b->reveal_until ? b->since + b->stay : b->reveal_until;
    return (b->since > 0 || b->reveal_until > 0) && now < until;
}

Box toast_box(int area_w, int area_h, float text_w)
{
    float u = ui_unit(area_h);
    Box b;
    /* The words with room each side for the tab's slanted ends, 40 tall, hanging from the top edge in the middle as the
     * game's title tab hangs from its panel: inside the game's top band (with the bar down it hangs from the bar's foot,
     * logic.h slide_top). */
    b.w = text_w + 2 * (22 + 40 * 30.0f / 37.0f) * u;
    b.h = 40 * u;
    b.x = ((float)area_w - b.w) / 2;
    b.y = 0;
    /* Clear of the menu, the question and the sound panel, which hang from the bar's foot at its right end (the sound
     * panel the widest, past the chips' row): its right end a menu gap left of them, moved left when the middle would
     * reach further (a narrow screen filled, as 5:4), never past the left edge's room. */
    float panels = QUIT_W > CHIPS_ROW_W ? QUIT_W : CHIPS_ROW_W;
    panels = SOUND_W > panels ? SOUND_W : panels;
    float limit = (float)area_w - (EDGE + panels + MENU_GAP) * u;
    if (b.x + b.w > limit)
        b.x = limit - b.w < EDGE * u ? EDGE * u : limit - b.w;
    return b;
}

/* The chip: a plate FPS_PLATE game pixels tall with the head's tube of four whole-pixel rows under it (fps_height), as
 * wide as its words (look_fps_width). The game's notes come right up to the sides, and a note of its third lower row
 * (its centre on line 693 of 768, measured in songs) has its silver ring ending on line 748 and its dark outline on 749
 * (measured where it passes the bottom right): so at the foot the chip stands under that line, its top on line 750 and
 * its foot on 767 at most (its 17 lines at a unit of 1). At the right it stands where the game's FREE PLAY stood
 * (freeplay.c leaves it out), its right end 8 game pixels left of the result panel's right frame line (x 1204 to 1208,
 * down to the picture's foot on the results), which FREE PLAY crossed; the song select's stage bar and the title's
 * copyright line end above it (lines 738 and 746). At the left it is 8 right of the game's badges (ID CARD, NET and
 * PATCH, to x 193). Both in the game's own pixels across, which a filled picture stretches. At the top it is 6 down
 * and 12 in from its side, in the game's top band, where no note comes. */
#define FPS_PLATE 13.0f
#define FPS_TOP_LINE 750.0f
#define PANEL_LINE 1204.0f
#define BADGES_END 193.0f
#define LABEL_GAP 8.0f

float fps_plate_h(float u)
{
    /* Whole pixels, so the plate's edges are sharp. */
    return roundf(FPS_PLATE * u);
}

int fps_tube_row(float u)
{
    /* A whole pixel a row, a logical pixel as the launcher's tube has it (art.py tube), never more than the unit. */
    int row = (int)floorf(u);
    return row < 1 ? 1 : row;
}

float fps_height(float u)
{
    /* The plate, then the tube's light, full and light rows and its shade. */
    return fps_plate_h(u) + 4.0f * (float)fps_tube_row(u);
}

Box fps_box(int area_w, int area_h, int corner, float width)
{
    float u = ui_unit(area_h);
    /* The game's own pixels to the area's, across (a filled picture stretches the game across) and down. */
    float sx = (float)area_w / (float)GAME_W, sy = (float)area_h / (float)GAME_H;
    Box b;
    b.w = width;
    b.h = fps_height(u);
    int right = corner == CORNER_TOP_RIGHT || corner == CORNER_BOTTOM_RIGHT;
    int foot = corner == CORNER_BOTTOM_LEFT || corner == CORNER_BOTTOM_RIGHT;
    if (foot)
        /* At the bottom right left of the result panel's line, at the bottom left right of the game's badges. */
        b.x = right ? (PANEL_LINE - LABEL_GAP) * sx - b.w : (BADGES_END + LABEL_GAP) * sx;
    else
        /* At the top 12 in from its side. */
        b.x = right ? (float)area_w - EDGE * u - b.w : EDGE * u;
    if (foot) {
        /* Its top on line 750, the first under the rings' outline (a hair under a whole line's rounding); with a unit
         * larger than the picture's (a small window at 150 % or 200 %) it stays whole in the picture, standing
         * higher. */
        float top = ceilf(FPS_TOP_LINE * sy - 0.01f);
        b.y = top + b.h <= (float)area_h ? top : (float)area_h - b.h;
    } else {
        /* At the top 6 down. */
        b.y = 6 * u;
    }
    b.x = roundf(b.x);
    b.y = roundf(b.y);
    return b;
}

int fps_whole(double fps)
{
    /* Nothing under 0, and three digits at most (a measuring run with the game's limiter taken out goes far past 60). */
    if (!(fps > 0))
        return 0;
    return fps >= 999.0 ? 999 : (int)floor(fps + 0.5);
}

int fps_short(double fps)
{
    /* The tests' own line for a count that holds 60 (59.5 a second, pace.py); none counted yet is not short. Over five
     * songs on the GPU at 1920x1080 and 240 Hz (2,469 half seconds) the game held 60 in 97 % of them, read 59.50 to
     * 60.50; frames late by two of that display's refreshes in a half second (8.3 ms in all) read 59, one frame missed
     * on a 60 Hz display 58. */
    return fps > 0 && fps_whole(fps) < 60;
}

void note_words(int korean, int aa_changed, int aa, int fps, char *out, int size)
{
    /* One short sentence, as the game says its own, then what the picture is now, in the launcher's words for it (the
     * Screen page's names): after "now", never in brackets, which read as the reason or the old setting. "Quality
     * lowered", as the Korean says (화질을 낮췄습니다): "lightened" read as a brighter picture. */
    const char *what;
    if (aa_changed)
        what = aa == AA_SSAA_2X ? "SSAA 2x" : aa == AA_FXAA ? "FXAA" : korean ? "안티에일리어싱 끔" : "Anti-aliasing off";
    else
        what = korean ? "부드럽게 확대" : "Smooth upscale";
    /* The rate its frames ran at (60 unless a song's native rate). */
    if (fps < GAME_FPS)
        fps = GAME_FPS;
    snprintf(out, (size_t)size,
             korean ? "%d FPS를 지키려고 화질을 낮췄습니다. 지금은 %s" : "Picture quality lowered to keep %d FPS: now %s", fps,
             what);
}

/* ------------------------------------------------------------------------------------------ the picture's place */

PicRect picture_rect(int cw, int ch, int fill)
{
    PicRect r = {0, 0, cw, ch};
    if (fill || cw <= 0 || ch <= 0)
        return r;
    if ((long long)cw * GAME_H > (long long)ch * GAME_W) {
        /* Wider than the game: its whole height, bars left and right (the width rounded to a whole pixel). */
        r.w = (int)(((long long)ch * GAME_W + GAME_H / 2) / GAME_H);
        r.x = (cw - r.w) / 2;
    } else if ((long long)cw * GAME_H < (long long)ch * GAME_W) {
        /* Taller: its whole width, bars above and below. */
        r.h = (int)(((long long)cw * GAME_H + GAME_W / 2) / GAME_W);
        r.y = (ch - r.h) / 2;
    }
    return r;
}

void render_size_after_reset(int own, int kept_w, int kept_h, int chosen_w, int chosen_h, int *w, int *h)
{
    /* openDMT3's own reset, with a size from before it: the game's targets live on at that size, so it stays. */
    int keep = own && kept_w > 0 && kept_h > 0;
    *w = keep ? kept_w : chosen_w;
    *h = keep ? kept_h : chosen_h;
}

void render_size_for(int cw, int ch, int fill, int max_w, int max_h, int *w, int *h)
{
    PicRect r = picture_rect(cw, ch, fill);
    /* Past the device's largest texture: the largest of the picture's shape that fits. */
    if (max_w > 0 && max_h > 0 && (r.w > max_w || r.h > max_h)) {
        double k = (double)max_w / r.w, kh = (double)max_h / r.h;
        if (kh < k)
            k = kh;
        r.w = (int)(r.w * k);
        r.h = (int)(r.h * k);
    }
    /* Smaller than the game's own picture either way: its own size (its art is drawn for it). */
    if (r.w < GAME_W || r.h < GAME_H) {
        r.w = GAME_W;
        r.h = GAME_H;
    }
    *w = r.w;
    *h = r.h;
}

long scale_edge(long v, int from, int to)
{
    /* In 64 bits, the half added away from zero before the division. */
    long long n = (long long)v * to;
    return (long)(n >= 0 ? (n + from / 2) / from : -((-n + from / 2) / from));
}

void game_from_client(int qx, int qy, int cw, int ch, int *gx, int *gy)
{
    /* As the helper's imul and idiv do: C's division, towards zero. */
    *gx = cw > 0 ? qx * GAME_W / cw : qx;
    *gy = ch > 0 ? qy * GAME_H / ch : qy;
}

/* One axis: the game pixel whose area holds the centre of picture pixel `p` (the picture `size` wide, starting at
 * `at`, the game `game` pixels across it): floor((p - at + 0.5) * game / size), in whole numbers. */
static long long game_axis(int p, int at, int size, int game)
{
    /* The centre's place times two, so the half pixel stays a whole number. */
    long long num = (long long)(2 * (p - at) + 1) * game, den = 2LL * size;
    /* C's division goes towards zero: a centre left of the picture (a bar) is rounded down all the same. */
    return num >= 0 ? num / den : -((-num + den - 1) / den);
}

void game_pixel_under(int px, int py, PicRect r, int *gx, int *gy)
{
    /* A picture of no size (none placed yet): the point as it is, as pointer_for_game hands it on. */
    *gx = r.w > 0 ? (int)game_axis(px, r.x, r.w, GAME_W) : px;
    *gy = r.h > 0 ? (int)game_axis(py, r.y, r.h, GAME_H) : py;
}

/* One axis: the client coordinate whose helper sum (q * game / client, towards zero) gives the game pixel under the
 * centre of picture pixel `p` (the picture `size` wide, starting at `at`). */
static int pointer_axis(int p, int at, int size, int client, int game)
{
    if (size <= 0 || client <= 0)
        return p;
    /* The game pixel whose area holds the centre (game_axis, the same sum a finger's point takes). */
    long long g = game_axis(p, at, size, game);
    /* The smallest q with q * game / client >= g (for g < 0 the largest with q * game / client <= g, as division goes
     * towards zero there): the first client coordinate inside that game pixel. */
    long long q = g >= 0 ? (g * client + game - 1) / game : -((-g * client + game - 1) / game);
    return (int)q;
}

void pointer_for_game(int px, int py, int cw, int ch, PicRect r, int *qx, int *qy)
{
    *qx = pointer_axis(px, r.x, r.w, cw, GAME_W);
    *qy = pointer_axis(py, r.y, r.h, ch, GAME_H);
}

/* ------------------------------------------------------------------------------------------------- slot index */

/* A key's first place: Fibonacci hashing of its address (its low bits are its alignment, the same for every key), the
 * product's top bits. */
static unsigned slot_home(const void *key)
{
    unsigned long long v = (unsigned long long)(uintptr_t)key * 0x9E3779B97F4A7C15ull;
    /* 8192 places: the product's top 13 bits. */
    return (unsigned)(v >> 51) & (SLOT_INDEX_SIZE - 1);
}

int slot_index_get(const SlotIndex *x, const void *key)
{
    unsigned mask = SLOT_INDEX_SIZE - 1;
    /* From its first place on, until the key or an empty place (where it would have been put). */
    for (unsigned i = slot_home(key), n = 0; n < SLOT_INDEX_SIZE; i = (i + 1) & mask, n++) {
        if (!x->key[i])
            return -1;
        if (x->key[i] == key)
            return x->slot[i];
    }
    return -1;
}

int slot_index_put(SlotIndex *x, const void *key, int slot)
{
    unsigned mask = SLOT_INDEX_SIZE - 1;
    /* The key's own place when it is in already, else the first empty one from its first place on. */
    for (unsigned i = slot_home(key), n = 0; n < SLOT_INDEX_SIZE; i = (i + 1) & mask, n++) {
        if (!x->key[i] || x->key[i] == key) {
            x->key[i] = key;
            x->slot[i] = slot;
            return 1;
        }
    }
    return 0;
}

void slot_index_del(SlotIndex *x, const void *key)
{
    unsigned mask = SLOT_INDEX_SIZE - 1, hole = slot_home(key);
    /* Its place, or nothing to do. */
    for (unsigned n = 0;; hole = (hole + 1) & mask, n++) {
        if (n == SLOT_INDEX_SIZE || !x->key[hole])
            return;
        if (x->key[hole] == key)
            break;
    }
    /* The keys after it, up to the next empty place, moved back into the hole when the hole lies between a key's first
     * place and where it is (so every key stays reachable from its first place), the hole moving on with each. */
    for (unsigned j = (hole + 1) & mask; x->key[j]; j = (j + 1) & mask) {
        unsigned home = slot_home(x->key[j]);
        if (((j - home) & mask) >= ((j - hole) & mask)) {
            x->key[hole] = x->key[j];
            x->slot[hole] = x->slot[j];
            hole = j;
        }
    }
    x->key[hole] = NULL;
}

/* Each result's word for the log and the launcher's note, in the order of ENGINE_* (opendmt3/client/actions.py reads
 * them back). */
const char *const ENGINE_NAMES[ENGINE_RESULTS] = {"off", "no-device", "no-client3", "no-answer", "none-shorter",
                                                  "locked", "refused", "unchanged", "held"};

unsigned engine_period_ask(unsigned def, unsigned step, unsigned min, unsigned max)
{
    /* Each number must be there, and in the order the API promises: minimum <= default <= maximum. */
    if (!def || !step || !min || !max || min > max || def < min || def > max)
        return 0;
    /* The minimum as a whole number of steps (it is one already when the driver keeps the rules): rounded up, so it
     * never asks for less than the driver offers. */
    unsigned ask = (min + step - 1) / step * step;
    /* Rounded past the maximum, or nothing shorter than the default: nothing to ask. */
    if (ask > max || ask >= def)
        return 0;
    return ask;
}

int engine_period_held(unsigned def, unsigned got)
{
    /* Read, and shorter than the default: the engine runs in shorter steps while the stream runs. */
    return got > 0 && got < def;
}

double engine_ms(unsigned frames, unsigned rate)
{
    /* No rate read: no time to give. */
    return rate ? frames * 1000.0 / rate : 0.0;
}

void engine_note(const EngineReport *r, char *out, int size)
{
    /* A result out of range is never written as some other's word. */
    const char *word = r->result >= 0 && r->result < ENGINE_RESULTS ? ENGINE_NAMES[r->result] : "unknown";
    /* The device by its GUID, as the launcher keeps its choice (format_guid's upper case with braces). */
    char device[39];
    format_guid(r->device, device);
    /* Words then numbers, one space apart, as key=value: the launcher takes the ones it knows. */
    snprintf(out, (size_t)size, "engine %s output=%s device=%s rate=%u default=%u step=%u min=%u max=%u before=%u "
             "asked=%u got=%u hr=0x%08lx", word, r->chosen ? "chosen" : "default", device, r->rate, r->def, r->step,
             r->min, r->max, r->before, r->asked, r->got, r->hr);
}

/* ---------------------------------------------------------------------------------------- the process's room */

int log_repeat_due(long n)
{
    /* The first, and every power of two after it: a run of a million says itself in twenty lines. */
    return n >= 1 && (n & (n - 1)) == 0;
}

void memory_tally_add(MemoryTally *t, unsigned long long size, int state)
{
    t->regions++;
    if (state == MEMORY_FREE) {
        t->free += size;
        /* A free region right after a free one grows the same block (the walk is in address order, each region
         * starting where the last ended): a walk may read one free stretch in pieces. */
        t->run += size;
        if (t->run > t->largest_free)
            t->largest_free = t->run;
        return;
    }
    /* A region in use ends the free block before it. */
    t->run = 0;
    if (state == MEMORY_RESERVED)
        t->reserved += size;
    else
        t->committed += size;
}

/* -------------------------------------------------------------------------------------------- the layer's slides */

/* A share held to 0..1. */
static float share01(float t)
{
    return t < 0.0f ? 0.0f : t > 1.0f ? 1.0f : t;
}

float slide_ease_down(float t)
{
    /* What is left of the way's time, cubed: quick at first, the last of the way the slowest. */
    float left = 1.0f - share01(t);
    return 1.0f - left * left * left;
}

float slide_ease_up(float t)
{
    /* The time gone, squared: slow at first, gathering speed (gentler than the way down's cubic, so the part is seen to
     * set out at once rather than wait and then be gone). */
    float done = share01(t);
    return done * done;
}

void slide_rest(Slide *s, float place)
{
    /* There, still: no way under way. */
    s->from = s->to = share01(place);
    s->began = 0;
    s->lasts = 0;
}

int slide_moving(const Slide *s, double now)
{
    /* A way with a length, its end not yet reached. */
    return s->lasts > 0 && now < s->began + s->lasts;
}

float slide_at(const Slide *s, double now)
{
    /* At rest, or past the way's end: where it was headed, exactly. */
    if (!slide_moving(s, now))
        return s->to;
    /* Before its start (a clock read a moment earlier): where it set out. */
    if (now <= s->began)
        return s->from;
    float t = (float)((now - s->began) / s->lasts);
    /* Down slows into its place, up gathers speed, each over the way's own length. */
    float pace = s->to > s->from ? slide_ease_down(t) : slide_ease_up(t);
    return s->from + (s->to - s->from) * pace;
}

void slide_aim(Slide *s, float target, double now, int animate)
{
    float here = slide_at(s, now);
    target = share01(target);
    /* Headed there already (a way under way keeps its own pace), or there: nothing changes. */
    if (target == s->to && (slide_moving(s, now) || here == target))
        return;
    s->from = here;
    s->to = target;
    s->began = now;
    /* The way's length, and the whole way's time for its direction: a way from midway takes its share of it. */
    float way = target > here ? target - here : here - target;
    double whole = target > here ? SLIDE_DOWN_MS : SLIDE_UP_MS;
    /* Windows' animation effects off: there at once. */
    s->lasts = animate ? whole * (double)way : 0.0;
}

float slide_rows(float place, float bar_h, float shade)
{
    /* The bar's foot below the top edge: its whole travel (its height and its shadow's room) times its place, less the
     * shadow's room, never above the edge nor below its height. */
    float rows = share01(place) * (bar_h + shade) - shade;
    return rows < 0.0f ? 0.0f : rows > bar_h ? bar_h : rows;
}

float slide_top(float place, float rows, float h, float shade)
{
    /* On the foot when in place; a whole travel (its height and its shadow's room) higher when out of sight. */
    return rows - (1.0f - share01(place)) * (h + shade);
}

int ui_hit_moved(const UiLayout *l, float x, float y, float bar_dy, float panel_dy)
{
    /* Nothing of the layer above the game's top edge: a part on its way out of it is cut there (post.c part_quad), and
     * above a kept picture is the window's bar, where a press is the game's as ever. */
    if (y < 0.0f)
        return HIT_NONE;
    /* The bar first: it lies over the panel while the panel slides out from under it. Its chips, then the rest of it,
     * where they stand now. */
    UiLayout bar = *l;
    bar.count = 0;
    bar.panel.w = 0;
    bar.bar.y += bar_dy;
    for (int i = 0; i < CHIPS; i++)
        bar.chip[i].y += bar_dy;
    int hit = ui_hit(&bar, x, y);
    if (hit != HIT_NONE)
        return hit;
    /* Then the panel and its answers where they stand now (none open: nothing more). */
    if (l->panel.w <= 0)
        return HIT_NONE;
    UiLayout panel = *l;
    panel.panel.y += panel_dy;
    panel.tab.y += panel_dy;
    panel.back.y += panel_dy;
    for (int i = 0; i < l->count && i < 8; i++) {
        panel.rows[i].y += panel_dy;
        panel.hit[i].y += panel_dy;
        panel.track[i].y += panel_dy;
    }
    /* The bar and its chips out of reach here (the pass above had them): only an answer or the panel can be hit. */
    panel.bar.y = -1e9f;
    for (int i = 0; i < CHIPS; i++)
        panel.chip[i].y = -1e9f;
    return ui_hit(&panel, x, y);
}

/* ---------------------------------------------------------------------------------------------- the sound's values */

const int EQ_HZ[EQ_BANDS] = {60, 250, 1000, 4000, 12000};
const char *const SOUND_NAMES[SOUND_VALUES] = {"master_volume", "music_volume", "key_volume", "eq_60",
                                               "eq_250", "eq_1k", "eq_4k", "eq_12k"};

void sound_values_default(SoundValues *s)
{
    /* The three volumes whole, every band flat. */
    for (int i = 0; i < SOUND_VALUES; i++)
        s->v[i] = i < SOUND_EQ0 ? 100 : 0;
}

int sound_value_clamp(int which, int value)
{
    /* A volume in percent, a band in dB. */
    int low = which < SOUND_EQ0 ? 0 : -EQ_MAX_DB, high = which < SOUND_EQ0 ? 100 : EQ_MAX_DB;
    return value < low ? low : value > high ? high : value;
}

/* The value a line names (its index), and where its value starts; -1 for any other line. */
static int sound_line(const char *line, int len, const char **value)
{
    /* Spaces before the name are no part of it. */
    while (len > 0 && (*line == ' ' || *line == '\t')) {
        line++;
        len--;
    }
    for (int i = 0; i < SOUND_VALUES; i++) {
        int n = (int)strlen(SOUND_NAMES[i]);
        const char *p = line + n;
        if (len <= n || strncmp(line, SOUND_NAMES[i], (size_t)n))
            continue;
        /* name, spaces, '=': that value's line. */
        while (p < line + len && (*p == ' ' || *p == '\t'))
            p++;
        if (p < line + len && *p == '=') {
            *value = p + 1;
            return i;
        }
    }
    return -1;
}

/* A UTF-8 byte order mark at a text's start (Notepad may save one): its length, or 0. */
static int bom_at(const char *text)
{
    return text && (unsigned char)text[0] == 0xEF && (unsigned char)text[1] == 0xBB && (unsigned char)text[2] == 0xBF
               ? 3
               : 0;
}

int sound_line_value(const char *line, int len, int *value)
{
    const char *v = NULL;
    int i = sound_line(line, len, &v);
    if (i < 0)
        return -1;
    const char *end = line + len;
    /* Spaces and tabs before the number. */
    while (v < end && (*v == ' ' || *v == '\t'))
        v++;
    /* A minus sign or none (no plus: one way to write a number), then one to four ASCII digits. */
    int minus = v < end && *v == '-';
    v += minus;
    int digits = 0, n = 0;
    while (v < end && *v >= '0' && *v <= '9' && digits < 5) {
        n = n * 10 + (*v - '0');
        digits++;
        v++;
    }
    /* After it only spaces, tabs and the line's own \r. */
    while (v < end && (*v == ' ' || *v == '\t' || *v == '\r'))
        v++;
    if (!digits || digits > 4 || v != end)
        return i;
    n = minus ? -n : n;
    /* Within the value's range, or the line is none the rule takes (a volume below 0, a band past 12 dB). */
    if (n != sound_value_clamp(i, n))
        return i;
    *value = n;
    return i;
}

unsigned sound_values_parse(const char *text, SoundValues *s, int *refused, const char **first_refused)
{
    unsigned named = 0;
    if (refused)
        *refused = 0;
    if (first_refused)
        *first_refused = NULL;
    /* A byte order mark at the start is no part of the first line. */
    text += bom_at(text);
    while (text && *text) {
        const char *end = strchr(text, '\n');
        int len = end ? (int)(end - text) : (int)strlen(text);
        int value = 0x7fffffff;
        int i = sound_line_value(text, len, &value);
        if (i >= 0 && value != 0x7fffffff) {
            /* A value the rule takes: read. */
            s->v[i] = value;
            named |= 1u << i;
        } else if (i >= 0) {
            /* A line naming a value with anything else: left as if it were not there, counted for the log. */
            if (refused)
                (*refused)++;
            if (first_refused && !*first_refused)
                *first_refused = text;
        }
        text = end ? end + 1 : text + len;
    }
    return named;
}

int sound_values_merge(const char *old, const SoundValues *s, unsigned changed, char *out, int size)
{
    int at = 0;
    unsigned written = 0;
    /* A byte order mark at the start is dropped: the file is written as UTF-8 without one, as the launcher writes it. */
    old += bom_at(old);
    /* Each line of the file as it is now: a changed value's line rewritten, every other line kept as it was. */
    while (old && *old) {
        const char *end = strchr(old, '\n');
        int len = end ? (int)(end - old) : (int)strlen(old);
        /* A line's own \r (a file saved by Notepad) is no part of it. */
        int text_len = len > 0 && old[len - 1] == '\r' ? len - 1 : len;
        const char *value = NULL;
        int i = sound_line(old, text_len, &value);
        int n;
        if (i >= 0 && (changed & (1u << i)) && !(written & (1u << i))) {
            n = snprintf(out + at, size > at ? (size_t)(size - at) : 0, "%s=%d\n", SOUND_NAMES[i], s->v[i]);
            written |= 1u << i;
        } else if (i >= 0 && (changed & (1u << i))) {
            /* A second line of a value already written: dropped, so the file says it once. */
            n = 0;
        } else {
            n = snprintf(out + at, size > at ? (size_t)(size - at) : 0, "%.*s\n", text_len, old);
        }
        if (n < 0 || at + n >= size)
            return -1;
        at += n;
        old = end ? end + 1 : old + len;
    }
    /* A changed value the file had no line for: added at its end. */
    for (int i = 0; i < SOUND_VALUES; i++) {
        if (!(changed & (1u << i)) || (written & (1u << i)))
            continue;
        int n = snprintf(out + at, size > at ? (size_t)(size - at) : 0, "%s=%d\n", SOUND_NAMES[i], s->v[i]);
        if (n < 0 || at + n >= size)
            return -1;
        at += n;
    }
    return at;
}

int game_volume_value(int percent)
{
    /* The percent on the game's 0 to 127, rounded to the nearest step, never 0 (values.to_game_volume). */
    int v = (int)lround(percent * 127.0 / 100.0);
    return v < 1 ? 1 : v > 127 ? 127 : v;
}

double game_curve_db(int value)
{
    /* Twice an amplitude's: the game's gain falls as the square of the value. */
    return 40.0 * log10((value < 1 ? 1 : value) / 127.0);
}

/* A DirectSound volume held to its range. */
static long within_volume(long v)
{
    return v > 0 ? 0 : v < -10000 ? -10000 : v;
}

long volume_moved(long game_v, int launch, int now)
{
    /* 0 %: silent, whatever the game set. */
    if (now <= 0)
        return -10000;
    /* The game made its volume from setting.ini's value of the launch percent: the move is its own curve's step from
     * that value to the one of the percent now, in hundredths of a dB. */
    double step = game_curve_db(game_volume_value(now)) - game_curve_db(game_volume_value(launch));
    return within_volume(game_v + lround(100.0 * step));
}

long volume_for_kind(long game_v, int kind, int launch, int now)
{
    if (kind == VOLUME_SONG)
        return volume_moved(game_v, launch, now);
    if (kind == VOLUME_KEYS) {
        /* openDMT3's own volume, by the game's curve from 100 %: the game's own setting never moved them. */
        if (now <= 0)
            return -10000;
        return within_volume(game_v + lround(100.0 * game_curve_db(game_volume_value(now))));
    }
    /* The menus' loops: as the game set them (the master moves them at the last stage). */
    return game_v;
}

/* RBJ's cookbook: a peak (shelf 0), a low shelf (1) or a high shelf (2) of `db` at `hz`, normalised (a0 = 1). */
static Biquad biquad(int shelf, double hz, double db, double rate)
{
    const double PI = 3.14159265358979323846;
    double A = pow(10.0, db / 40.0), w = 2.0 * PI * hz / rate, cw = cos(w), sw = sin(w);
    double b0, b1, b2, a0, a1, a2;
    if (!shelf) {
        /* A peak an octave and a third wide (Q 1). */
        double alpha = sw / 2.0;
        b0 = 1 + alpha * A;
        b1 = -2 * cw;
        b2 = 1 - alpha * A;
        a0 = 1 + alpha / A;
        a1 = -2 * cw;
        a2 = 1 - alpha / A;
    } else {
        /* A shelf of slope 1. */
        double alpha = sw / 2.0 * sqrt(2.0), sa = 2 * sqrt(A) * alpha, s = shelf == 1 ? 1.0 : -1.0;
        b0 = A * ((A + 1) - s * (A - 1) * cw + sa);
        b1 = s * 2 * A * ((A - 1) - s * (A + 1) * cw);
        b2 = A * ((A + 1) - s * (A - 1) * cw - sa);
        a0 = (A + 1) + s * (A - 1) * cw + sa;
        a1 = -s * 2 * ((A - 1) + s * (A + 1) * cw);
        a2 = (A + 1) + s * (A - 1) * cw - sa;
    }
    Biquad q = {(float)(b0 / a0), (float)(b1 / a0), (float)(b2 / a0), (float)(a1 / a0), (float)(a2 / a0)};
    return q;
}

int volume_kind(int looping, unsigned long size, unsigned long bytes_a_second)
{
    /* A loop: the menus'; a buffer of 10 s or more played once: a song's music; the rest the key sounds'. */
    if (looping)
        return VOLUME_MENU;
    return bytes_a_second && size >= 10 * bytes_a_second ? VOLUME_SONG : VOLUME_KEYS;
}

int volume_reapply(int applied, int kind_now, int moved_now)
{
    /* Its kind's volume moved, or its volume last set for the other kind. */
    return moved_now || (applied && applied != kind_now + 1);
}

/* One biquad's gain in dB at the angle w (radians a sample): |b0 + b1 z^-1 + b2 z^-2| / |1 + a1 z^-1 + a2 z^-2|. */
static double biquad_db(const Biquad *q, double w)
{
    double c1 = cos(w), s1 = sin(w), c2 = cos(2 * w), s2 = sin(2 * w);
    double nr = q->b0 + q->b1 * c1 + q->b2 * c2, ni = -(q->b1 * s1 + q->b2 * s2);
    double dr = 1 + q->a1 * c1 + q->a2 * c2, di = -(q->a1 * s1 + q->a2 * s2);
    return 10.0 * log10((nr * nr + ni * ni) / (dr * dr + di * di));
}

double mix_curve_db(const MixShape *m, double hz, int rate)
{
    const double PI = 3.14159265358979323846;
    double w = 2.0 * PI * hz / rate, db = 0;
    /* The bands one after the other: their gains in dB add up. */
    for (int b = 0; b < m->bands; b++)
        db += biquad_db(&m->band[b], w);
    return db;
}

void mix_shape(MixShape *m, const SoundValues *s, int rate)
{
    memset(m, 0, sizeof *m);
    /* Only the bands that are not flat run (a flat one changes nothing), and only below the rate's half: one at or
     * above it (12 kHz at 22050 Hz or less) is left off, and said so (`dropped`). */
    for (int b = 0; b < EQ_BANDS; b++) {
        if (!s->v[SOUND_EQ0 + b])
            continue;
        if (rate <= 2 * EQ_HZ[b]) {
            m->dropped |= 1u << b;
            continue;
        }
        m->band[m->bands++] = biquad(b == 0 ? 1 : b == EQ_BANDS - 1 ? 2 : 0, EQ_HZ[b], s->v[SOUND_EQ0 + b], rate);
        m->mask |= 1u << b;
    }
    /* The automatic preamp: the curve's highest gain over the hearing range (20 Hz to 20 kHz, or to just below half
     * the rate), read at 96 points a twelfth of an octave or so apart, taken off before the bands, so a boost raises
     * its band over the others and never takes the mix past where it was (neighbouring peaks add up: every band at
     * +12 dB reaches +14 dB between them). */
    double top = 0, high = rate * 0.45 < 20000.0 ? rate * 0.45 : 20000.0;
    for (int k = 0; k < 96 && m->bands; k++) {
        double hz = 20.0 * pow(high / 20.0, k / 95.0), db = mix_curve_db(m, hz, rate);
        if (db > top)
            top = db;
    }
    /* At each band's own middle too: the grid could pass a narrow peak's top by. */
    for (int b = 0; b < EQ_BANDS && m->bands; b++) {
        double db = EQ_HZ[b] < high ? mix_curve_db(m, EQ_HZ[b], rate) : 0;
        if (db > top)
            top = db;
    }
    m->preamp_db = (float)-top;
    m->gain = (float)(s->v[SOUND_MASTER] / 100.0 * pow(10.0, -top / 20.0));
    m->on = m->bands > 0 || s->v[SOUND_MASTER] != 100;
}

/* One sample of channel c through every band (transposed direct form II), after the master volume and the preamp. */
static float mix_sample(const MixShape *m, MixState *st, float x, int c)
{
    x *= m->gain;
    for (int b = 0; b < m->bands; b++) {
        const Biquad *q = &m->band[b];
        float y = q->b0 * x + st->z1[b][c];
        st->z1[b][c] = q->b1 * x - q->a1 * y + st->z2[b][c];
        st->z2[b][c] = q->b2 * x - q->a2 * y;
        x = y;
    }
    return x;
}

/* After a run: a state value that is not a finite number (a NaN came in) starts the whole state again, so one bad
 * sample never silences the stream for good; one too small to be heard is taken to 0 (no denormal numbers). */
static void mix_clean(MixState *st)
{
    float *z = &st->z1[0][0];
    int n = (int)(sizeof *st / sizeof *z), bad = 0;
    for (int i = 0; i < n; i++) {
        if (!isfinite(z[i]))
            bad = 1;
        else if (fabsf(z[i]) < 1e-20f)
            z[i] = 0.0f;
    }
    if (bad)
        memset(st, 0, sizeof *st);
}

/* A sample held within full scale (the last guard: the preamp keeps a steady sound below it). */
static float within_full_scale(float y)
{
    /* A NaN out of a NaN in goes out as silence. */
    if (!(y == y))
        return 0.0f;
    return y > 1.0f ? 1.0f : y < -1.0f ? -1.0f : y;
}

void mix_run_float(const MixShape *m, MixState *st, float *x, int frames, int channels)
{
    if (!m->on || channels < 1 || channels > MIX_CHANNELS)
        return;
    for (int i = 0; i < frames * channels; i++)
        x[i] = within_full_scale(mix_sample(m, st, x[i], i % channels));
    mix_clean(st);
}

void mix_run_s16(const MixShape *m, MixState *st, int16_t *x, int frames, int channels)
{
    if (!m->on || channels < 1 || channels > MIX_CHANNELS)
        return;
    for (int i = 0; i < frames * channels; i++) {
        float y = within_full_scale(mix_sample(m, st, x[i] / 32768.0f, i % channels)) * 32768.0f;
        /* Within the 16 bits: +1.0 is one step past their top, so it is held there, never wrapped round. */
        x[i] = (int16_t)(y > 32767.0f ? 32767 : y < -32768.0f ? -32768 : lrintf(y));
    }
    mix_clean(st);
}

void mix_run_s32(const MixShape *m, MixState *st, int32_t *x, int frames, int channels)
{
    if (!m->on || channels < 1 || channels > MIX_CHANNELS)
        return;
    for (int i = 0; i < frames * channels; i++) {
        double y = (double)within_full_scale(mix_sample(m, st, (float)(x[i] / 2147483648.0), i % channels)) *
                   2147483648.0;
        x[i] = (int32_t)(y > 2147483647.0 ? 2147483647 : y < -2147483648.0 ? -2147483648.0 : llrint(y));
    }
    mix_clean(st);
}

/* ----------------------------------------------------------------------------------------- the native rate */

/* The song states' class tables in the build measured: CViewerState, CDemoState, CInGameTutorialState, CTutorialState
 * and the main game's own (each one's update, its table's slot 9, calls the score player's update 0x7007d0). */
const uint32_t NATIVE_SONG_TABLES[NATIVE_SONG_STATES] = {0x00756014, 0x0075714c, 0x00759734, 0x0075994c, 0x00766474};

int native_song_state(uint32_t table)
{
    for (int i = 0; i < NATIVE_SONG_STATES; i++)
        if (NATIVE_SONG_TABLES[i] == table)
            return 1;
    return 0;
}

int native_rate(int refresh_hz, int own_clock, int motion)
{
    /* The client's own steps (its limiter in): its 60, as before. */
    if (!own_clock)
        return 0;
    /* The CRT beam and black frames show 60 a second frames over several refreshes: theirs to keep (any other motion
     * choice leaves the songs to the native rate). */
    if (motion == MOTION_CRT || motion == MOTION_BFI)
        return 0;
    /* A display at 60 (or one that says no rate) has no more refreshes to fill; past the highest, none. */
    if (refresh_hz <= 61 || refresh_hz > NATIVE_HIGHEST)
        return 0;
    return refresh_hz;
}

int native_motion(int motion, int subframes)
{
    /* Shown over refreshes of its own: the songs stay at 60 for it; else it is not running, and nothing to keep. */
    return subframes >= 2 ? motion : MOTION_OFF;
}

const char *const NATIVE_WHY_NAMES[NATIVE_WHYS] = {"screen",  "pacing",    "motion", "display",
                                                  "unknown", "measuring", "build",  "turns"};

/* The one step in Windows' display settings that gives the songs more (refresh_advice), with "; " before it, into
 * `out`; "" when there is none. */
static void screen_step(char *out, size_t n, const ScreenRates *s)
{
    int advice = s ? refresh_advice(s->now, s->highest, s->signal) : REFRESH_AS_IS;
    if (advice == REFRESH_DYNAMIC)
        snprintf(out, n, "; Windows' dynamic refresh rate gives programs %d Hz while the monitor runs at %d Hz: choose "
                 "%d Hz in place of Dynamic in Windows' display settings", s->now, s->signal, s->signal);
    else if (advice == REFRESH_SET_LOWER)
        snprintf(out, n, "; the screen is set to %d Hz, up to %d Hz at its size: choose %d Hz in Windows' display "
                 "settings", s->now, s->highest, s->highest);
    else if (n)
        out[0] = 0;
}

int native_line(char *out, size_t n, int rate, int refresh_hz, double refresh_exact, int own_clock, int motion,
                int off, const char *not_turned, int turned_why, const ScreenRates *screen)
{
    char step[200];
    if (!out || !n)
        return NATIVE_WHY_SCREEN;
    if (rate) {
        /* The exact rate said only where it is not the whole hertz (a hundredth apart or more: 164.8 for 164); then
         * the step that gives the songs more where the screen could. */
        double apart = refresh_exact - (double)refresh_hz;
        screen_step(step, sizeof step, screen);
        if (refresh_exact > 0.0 && (apart >= 0.005 || apart <= -0.005))
            snprintf(out, n, "song states at %d Hz (%.2f exactly), a frame each refresh; every other state at 60%s",
                     rate, refresh_exact, step);
        else
            snprintf(out, n, "song states at %d Hz, a frame each refresh; every other state at 60%s", rate, step);
        return NATIVE_WHY_SCREEN;
    }
    /* The rate the display would give the songs, for the reasons that come after the player's own choices. */
    int asked = native_rate(refresh_hz, own_clock, motion);
    if (!own_clock) {
        snprintf(out, n, "every state at 60 (the client's own steps)");
        return NATIVE_WHY_PACING;
    }
    if (motion == MOTION_CRT || motion == MOTION_BFI) {
        snprintf(out, n, "every state at 60 (the CRT beam or black frames)");
        return NATIVE_WHY_MOTION;
    }
    if (!asked && refresh_hz > 0) {
        /* The display's rate as it was read (59.94 says why better than its mode's 59), and the step that gives more
         * where the screen could. */
        screen_step(step, sizeof step, screen);
        snprintf(out, n, "every state at 60 (the display at %.2f Hz%s)",
                 refresh_exact > 0.0 ? refresh_exact : (double)refresh_hz, step);
        return NATIVE_WHY_DISPLAY;
    }
    if (!asked) {
        snprintf(out, n, "every state at 60 (the display's rate not known)");
        return NATIVE_WHY_UNKNOWN;
    }
    if (off) {
        snprintf(out, n, "every state at 60 (OPENDMT3_NATIVE=off, measuring)");
        return NATIVE_WHY_MEASURING;
    }
    /* The turns not made: native.c says why (another build's place, a turn not written). */
    snprintf(out, n, "every state at 60 (%s)", not_turned && *not_turned ? not_turned
             : "the game's code is not as measured");
    return turned_why == NATIVE_WHY_TURNS ? NATIVE_WHY_TURNS : NATIVE_WHY_BUILD;
}

void tick_clock_start(TickClock *c, int64_t at)
{
    /* The stretch's first tick at `at`, taken by the frame that began it. */
    c->start = at;
    c->taken = 1;
}

int tick_clock_frame(TickClock *c, int64_t due, int64_t period, int64_t frequency)
{
    /* No counter: one tick a frame, as at 60. */
    if (frequency <= 0)
        return 1;
    /* The ticks due by half a frame after this frame's time: tick m is due at start + m frequency / 60, so those up to
     * m = floor(until * 60 / frequency), counted from 0 (whole numbers: no drift over a song). */
    int64_t until = due + period / 2 - c->start;
    if (until < 0)
        return 0;
    int64_t upto = until * GAME_FPS / frequency + 1;
    int64_t n = upto - c->taken;
    if (n <= 0)
        return 0;
    /* A stall or a hold: one tick, the stretch counted again from this frame (as the game at 60 loses that time). */
    if (n > NATIVE_TICKS_MOST) {
        tick_clock_start(c, due);
        return 1;
    }
    c->taken = upto;
    return (int)n;
}

float tick_clock_share(const TickClock *c, int64_t due, int64_t frequency)
{
    if (frequency <= 0 || c->taken <= 0)
        return 0.0f;
    /* The last tick taken is tick taken - 1, due at start + (taken - 1) frequency / 60 (whole numbers, as the ticks). */
    int64_t last = c->start + (c->taken - 1) * frequency / GAME_FPS;
    double share = (double)(due - last) * GAME_FPS / (double)frequency;
    /* Before it (a frame a little early) as on it; never a whole step or more (that is the next tick's). */
    if (share <= 0.0)
        return 0.0f;
    return share < 0.999 ? (float)share : 0.999f;
}

float native_hud_divisor(int rate)
{
    /* The game's own at 60 (and with no rate). */
    if (rate <= GAME_FPS)
        return (float)GAME_FPS;
    return (float)(61.0 * (double)rate / (double)GAME_FPS - 0.5);
}

float native_hud_step(int rate, int64_t after, int64_t period, int64_t frequency)
{
    float on_time = native_hud_divisor(rate);
    /* No rate or no frame length: the step on time. */
    if (rate <= GAME_FPS || period <= 0 || frequency <= 0)
        return on_time;
    /* Sooner than a quarter of a frame (a reset's first frame) or later than NATIVE_TICKS_MOST 60ths (a stall or a hold:
     * the game at 60 loses that time too): as on time. */
    if (after < period / 4 || after > (int64_t)NATIVE_TICKS_MOST * frequency / GAME_FPS)
        return on_time;
    /* The step in proportion to the time shown: a frame twice as long steps twice as far. */
    return (float)((double)on_time * (double)period / (double)after);
}

void vp_gather_start(VpGather *g)
{
    memset(g, 0, sizeof *g);
}

int vp_gather(VpGather *g, uint32_t player, int dt, long frame, int ticks, int *first_dt, int *steady)
{
    /* The player's slot: its own, else a free one, else the one updated longest ago among those probed. */
    unsigned at = (unsigned)((player >> 4) * 2654435761u) % VP_GATHER_ROOM;
    VpKept *e = NULL, *oldest = NULL;
    for (int i = 0; i < VP_GATHER_PROBES; i++) {
        VpKept *s = &g->slot[(at + (unsigned)i) % VP_GATHER_ROOM];
        if (s->player == player) {
            e = s;
            break;
        }
        if (!s->player) {
            /* A free slot: this player's first update (none of its own further on, as none is ever taken out). */
            e = s;
            e->player = player;
            e->kept = 0;
            e->frame = frame - 1;
            e->ran = -1;
            break;
        }
        if (!oldest || s->frame < oldest->frame)
            oldest = s;
    }
    if (!e) {
        /* No room near its place: the one updated longest ago is forgotten for it. */
        e = oldest;
        e->player = player;
        e->kept = 0;
        e->frame = frame - 1;
        e->ran = -1;
        g->forgot++;
    }
    /* Not updated in the frame before (nor earlier in this one): what was kept is of a time it was let be, and its
     * values may be of an older step than its time (it is steady again once it has run). */
    if (e->frame != frame && e->frame != frame - 1) {
        e->kept = 0;
        e->ran = -1;
    }
    e->kept += dt;
    e->frame = frame;
    if (steady)
        *steady = e->ran >= 0;
    if (ticks <= 0) {
        /* No 60 Hz tick in this frame: the ms kept for the next that has one. */
        *first_dt = 0;
        return 0;
    }
    /* A tick: every ms kept to the first run, nothing to any more (several ticks only below 60 a second). */
    *first_dt = e->kept;
    e->kept = 0;
    e->ran = frame;
    return ticks;
}

long vp_gather_ran(const VpGather *g, uint32_t player)
{
    /* The player's slot, probed as vp_gather finds it. */
    unsigned at = (unsigned)((player >> 4) * 2654435761u) % VP_GATHER_ROOM;
    for (int i = 0; i < VP_GATHER_PROBES; i++) {
        const VpKept *s = &g->slot[(at + (unsigned)i) % VP_GATHER_ROOM];
        if (s->player == player)
            return s->ran;
        if (!s->player)
            break;
    }
    return -1;
}

/* A word or a float of the game's memory at a 32-bit address (vp_between: the visual players' own fields). */
static const int32_t *vp_words(uint32_t at)
{
    return (const int32_t *)(uintptr_t)at;
}

void vp_between(uint32_t visual, uint32_t block, float f)
{
    /* Nothing to move: no visual, or on a step (the drawn values the game's own). */
    if (!visual || !block || !(f > 0.0f) || !(f < 1.0f))
        return;
    int layers = vp_words(visual + 0x18)[0];
    if (layers <= 0 || layers > VP_LAYERS)
        return;
    /* The frame the last step was for and the next step's; whether value 25 is the player's own. */
    int32_t frame = vp_words(block + 0xb284)[0], next = vp_words(block + 0xb288)[0];
    int own25 = *(const uint8_t *)(uintptr_t)(block + 0xb290) != 0;
    for (int l = 0; l < layers; l++) {
        const int32_t *layer = vp_words(visual + 0x20 + (uint32_t)l * 0x7e0);
        int32_t keys = layer[0x1d9];
        uint32_t list = (uint32_t)layer[0x1da];
        int32_t k = vp_words(block + 0xb000 + 4u * (uint32_t)l)[0];
        /* No keys, done (-1), or a key past the list: as it is. */
        if (keys <= 0 || !list || k < 0 || k >= keys)
            continue;
        const int32_t *key = vp_words(list + (uint32_t)k * 0x7c);
        /* Not started yet (the game draws it only once its frame comes). */
        if (frame - key[0] < 0)
            continue;
        /* The step the next one takes: the next key's when it moves on to it there (the game's own test: the next
         * key's frame is the next step's and not this key's own), but the layer's last key ends it with this one's. */
        const int32_t *use = key;
        if (next != key[0] && k + 1 < keys && key[0x1f] == next && k + 1 < keys - 1)
            use = key + 0x1f;
        /* A key that sets the values holds them until its next step. */
        if (*(const int16_t *)((const uint8_t *)use + 4) == 0)
            continue;
        const float *acc = (const float *)(uintptr_t)(block + (uint32_t)l * 0x74);
        float *out = (float *)(uintptr_t)(block + 0x3a00 + (uint32_t)l * 0x74);
        const float *steps = (const float *)(use + 2);
        for (int i = 0; i <= 25; i++) {
            /* The image and the two values never stepped as they are; value 25 too when the player's own. */
            if ((i >= 18 && i <= 20) || (i == 25 && own25))
                continue;
            out[i] = acc[i] + steps[i] * f;
        }
    }
}

/* --------------------------------------------------------------------------------------- measuring: the watch */

/* A hexadecimal number at *p (0x optional), *p moved past it; 0 when there were no digits or too many. */
static int watch_hex(const char **p, uint32_t *out)
{
    const char *c = *p;
    /* The optional 0x. */
    if (c[0] == '0' && (c[1] == 'x' || c[1] == 'X'))
        c += 2;
    uint32_t v = 0;
    int digits = 0;
    for (;; c++) {
        int d;
        /* One hexadecimal digit, either case. */
        if (*c >= '0' && *c <= '9')
            d = *c - '0';
        else if (*c >= 'a' && *c <= 'f')
            d = *c - 'a' + 10;
        else if (*c >= 'A' && *c <= 'F')
            d = *c - 'A' + 10;
        else
            break;
        /* More than eight digits do not fit a 32-bit address. */
        if (++digits > 8)
            return 0;
        v = v * 16 + (uint32_t)d;
    }
    if (!digits)
        return 0;
    *out = v;
    *p = c;
    return 1;
}

int watch_parse(const char *text, WatchItem *items, int room)
{
    /* The value types by name, in WATCH_*'s order. */
    static const char *const types[] = {"i32", "u32", "x32", "i8", "u8", "i16", "u16", "f32", "f64"};
    int n = 0;
    const char *p = text;
    if (!p)
        return -1;
    while (*p) {
        /* Empty items (";;", a ';' at the end) are none. */
        if (*p == ';') {
            p++;
            continue;
        }
        if (n >= room)
            return -1;
        WatchItem *it = &items[n];
        memset(it, 0, sizeof *it);
        /* The name: letters, digits and '_' up to '=' (at least one, shorter than WATCH_NAME). */
        int len = 0;
        while (*p && *p != '=') {
            if (!(isalnum((unsigned char)*p) || *p == '_') || len >= WATCH_NAME - 1)
                return -1;
            it->name[len++] = *p++;
        }
        if (!len || *p != '=')
            return -1;
        p++;
        /* The fixed address it starts at. */
        if (!watch_hex(&p, &it->base))
            return -1;
        /* The steps through pointers, each with its offset and the table asked for. */
        while (*p == '>') {
            p++;
            if (it->steps >= WATCH_STEPS || !watch_hex(&p, &it->off[it->steps]))
                return -1;
            if (*p == '@') {
                p++;
                if (!watch_hex(&p, &it->table[it->steps]))
                    return -1;
            }
            it->steps++;
        }
        /* The type, or i32. */
        it->type = WATCH_I32;
        if (*p == ':') {
            p++;
            int found = -1;
            for (int t = 0; t < (int)(sizeof types / sizeof types[0]); t++) {
                size_t l = strlen(types[t]);
                /* The whole name, up to the item's end. */
                if (!strncmp(p, types[t], l) && (p[l] == ';' || p[l] == '\0')) {
                    found = t;
                    p += l;
                    break;
                }
            }
            if (found < 0)
                return -1;
            it->type = found;
        }
        /* The item ends here. */
        if (*p && *p != ';')
            return -1;
        n++;
    }
    return n;
}

int watch_size(int type)
{
    switch (type) {
    case WATCH_I8:
    case WATCH_U8:
        return 1;
    case WATCH_I16:
    case WATCH_U16:
        return 2;
    case WATCH_F64:
        return 8;
    default:
        return 4;
    }
}

void watch_format(int type, const void *value, char *out, size_t room)
{
    /* Each read through memcpy: the game's fields need not be aligned. */
    switch (type) {
    case WATCH_I8: {
        int8_t v;
        memcpy(&v, value, 1);
        snprintf(out, room, "%d", v);
        break;
    }
    case WATCH_U8: {
        uint8_t v;
        memcpy(&v, value, 1);
        snprintf(out, room, "%u", v);
        break;
    }
    case WATCH_I16: {
        int16_t v;
        memcpy(&v, value, 2);
        snprintf(out, room, "%d", v);
        break;
    }
    case WATCH_U16: {
        uint16_t v;
        memcpy(&v, value, 2);
        snprintf(out, room, "%u", v);
        break;
    }
    case WATCH_U32: {
        uint32_t v;
        memcpy(&v, value, 4);
        snprintf(out, room, "%lu", (unsigned long)v);
        break;
    }
    case WATCH_X32: {
        uint32_t v;
        memcpy(&v, value, 4);
        snprintf(out, room, "%08lx", (unsigned long)v);
        break;
    }
    case WATCH_F32: {
        float v;
        memcpy(&v, value, 4);
        /* Enough digits to tell steps of a float apart. */
        snprintf(out, room, "%.9g", (double)v);
        break;
    }
    case WATCH_F64: {
        double v;
        memcpy(&v, value, 8);
        snprintf(out, room, "%.17g", v);
        break;
    }
    default: {
        int32_t v;
        memcpy(&v, value, 4);
        snprintf(out, room, "%ld", (long)v);
        break;
    }
    }
}
