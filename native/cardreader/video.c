/*
 * The game's background videos decoded ahead of time, off its own frame.
 *
 * The client plays its videos (a song's background, a screen's) with Bink: about 30 times a second it locks the
 * video's textures, has Bink decode the next frame into them and unlocks them, all on the thread that makes its frames.
 * Decoding a frame takes about as long as a whole frame has at 240 Hz (4.2 ms), so each of those frames came late,
 * whatever the graphics card: one in eight at 240 Hz. Bink decodes on threads of its own too, when asked: the frame
 * after the one just shown is handed to them as soon as the game has stepped the video on, a whole video frame (33 ms)
 * before it is due, into memory of openDMT3's own, and when the game asks for it there is only its picture to copy.
 *
 * The way to the screen is the same. The game locks the video's six textures, has the frame decoded into them and lets
 * them go, each a wait for Direct3D; ours are dynamic ones, written whole with a lock that waits for nothing, in the
 * game's place in its own record, so it draws with them as it does with its own. The frame made ahead goes into the set
 * not shown between two of the game's frames, its copying (a megabyte and a half) on a thread of openDMT3's; when the game
 * asks for the frame, only the set's number changes.
 *
 * Nothing else changes. Bink's clock counts a frame as played when the game asks for it, as before, so the video keeps
 * its time; and a video's first frame (made while the song loads, on whichever thread loads it) stays as the client makes
 * it, so a video that is loaded but not played takes no memory here. The calls the game makes with a frame under way (to
 * another place in the video, its closing) wait for it first, since Bink does nothing while one is.
 *
 * Decoded ahead only for the build of Bink the client came with, and with textures of ours only in the build of the client
 * measured (two of its calls are turned, when they are as measured): any other is left as it is, and the log says so.
 */
#include "ingame.h"
#include "video.h"

#include <d3d9.h>
#include <stddef.h>
#include <string.h>

/* The client holds up to 30 videos at a time. */
#define FILMS 32
/* Frames under way at a time, each on two threads of its own. Never two on one thread: a thread of this build of Bink
 * says a frame is done in a queue that takes nothing more until it is read (its room is counted the wrong way round), so
 * a second frame's word is lost and the wait for it never ends. One video plays at a time, two while one screen goes over
 * to the next; a third decodes on the game's frame, as the client has it. */
#define PAIRS 2
/* A frame not done after this many tenths of a second is taken for lost, and made on the game's frame. */
#define LOST_AFTER 20
/* A plane's rows in our memory start on this many bytes, as the fastest of Bink's copies wants them (16) and the
 * processor's cache keeps them (64). */
#define ROW_ALIGN 64
/* The largest picture taken over (the game's are 1280x720 and less): more is not the structure expected. */
#define SIDE_MOST 4096

/* A plane on its way into its texture, for the thread that copies. */
typedef struct {
    const BYTE *from;
    BYTE *to;
    uint32_t from_pitch, w, h;
    ptrdiff_t to_pitch;
    IDirect3DTexture9 *locked; /* NULL: the video has no such plane */
} PlaneCopy;

/* A video the game has open. */
typedef struct {
    uint32_t *video;       /* Bink's structure (NULL: a free place) */
    VideoBuffers *theirs;  /* the game's frame buffers, its textures' memory while it has them locked */
    VideoBuffers ours;     /* ours, which Bink decodes into once the video plays */
    BYTE *memory;          /* their memory (NULL: still the game's own buffers) */
    long decoded;          /* frames the game asked for */
    int left;              /* 1: left as the client has it (no memory, or not the buffers expected) */
    int under_way, pair;   /* the next frame is being made on Bink's threads, these two */
    int made;              /* it is made, its wait over, before the game asked for it (Bink's words put back until then) */
    int filled;            /* and in its textures */
    int filling;           /* or on its way there: its textures locked, their planes copied on the thread for it */
    volatile LONG copying; /* not copied yet */
    PlaneCopy copies[VIDEO_PLANES];
    uint32_t was[3], now[3]; /* Bink's words for the frames decoded (WORDS) before that frame and after it */
    /* Our textures, in the game's record (`ours_shown`) with one more hold each for it, and the game's own meanwhile. */
    int ours_shown, no_textures;
    IDirect3DTexture9 *own[2][VIDEO_PLANES], *kept[2][VIDEO_PLANES];
} Film;

/* Bink's words that a decoded frame changes and the game, or Bink's own later steps, go by. */
static const int WORDS[3] = {VIDEO_WORD_PLAYED, VIDEO_WORD_LAST, VIDEO_WORD_MADE};

static VideoCalls g_real;
static VideoLock g_lock;
static VideoUnlock g_unlock;
static int g_ahead_on;
static Film g_films[FILMS];
/* The places are looked through by the game's thread and, while a song loads, by its loader's: held for a few reads and
 * writes (a film's own state is only ever one thread's at a time, as Bink's structure is). */
static volatile LONG g_busy;
/* Frames under way; each pair of Bink's threads: whether it runs (0: not asked for yet, 1: it does, -1: it would not
 * start), and whether a frame is under way on it. */
static int g_under_way, g_threads[PAIRS], g_taken[PAIRS];
/* The thread the videos play on: the first that asks for a video's second frame. */
static DWORD g_thread;
static VideoCounts g_counts;
/* The ticks the copying took, on its own thread, since they were last said. */
static volatile LONG g_copied;
static LONGLONG g_all_ticks;
/* Textures of videos closed, kept for the next (making one takes a frame's time on some cards): a video's at a time, and
 * one more's. */
#define SPARES 16
static struct {
    IDirect3DTexture9 *t;
    uint32_t w, h;
} g_spare[SPARES];

/* The thread that copies: its work in a ring (the videos' thread writes, it reads), one count of the semaphore each. */
#define COPIES 64
static Film *volatile g_copies[COPIES];
static LONG g_copies_put;
static HANDLE g_copy_wake;
static int g_copy_runs; /* 0: not asked for yet, 1: it runs, -1: it would not start */
static int g_filling;   /* videos on their way into their textures */

static LONGLONG ticks_now(void)
{
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    return t.QuadPart;
}

static void hold_places(void)
{
    while (InterlockedCompareExchange(&g_busy, 1, 0))
        YieldProcessor();
}

static void free_places(void)
{
    InterlockedExchange(&g_busy, 0);
}

/* The video's place, taken now when it has none and `make` is set (NULL: none, or no room). */
static Film *film_of(void *video, int make)
{
    Film *found = NULL, *room = NULL;
    hold_places();
    for (int i = 0; i < FILMS && !found; i++) {
        if (g_films[i].video == video)
            found = &g_films[i];
        else if (!g_films[i].video && !room)
            room = &g_films[i];
    }
    if (!found && make && room) {
        memset(room, 0, sizeof *room);
        room->video = video;
        found = room;
    }
    free_places();
    return found;
}

void video_use(const VideoCalls *real, int ahead)
{
    for (int i = 0; i < FILMS; i++) {
        if (g_films[i].memory)
            VirtualFree(g_films[i].memory, 0, MEM_RELEASE);
    }
    memset(g_films, 0, sizeof g_films);
    memset(g_spare, 0, sizeof g_spare);
    g_lock = NULL;
    g_unlock = NULL;
    memset(&g_counts, 0, sizeof g_counts);
    g_real = *real;
    g_ahead_on = ahead;
    g_under_way = g_filling = 0;
    memset(g_threads, 0, sizeof g_threads);
    memset(g_taken, 0, sizeof g_taken);
    g_thread = 0;
}

void video_use_textures(VideoLock lock, VideoUnlock unlock)
{
    g_lock = lock;
    g_unlock = unlock;
}

VideoCounts video_counts(void)
{
    VideoCounts c = g_counts;
    memset(&g_counts, 0, sizeof g_counts);
    c.copied = InterlockedExchange(&g_copied, 0);
    return c;
}

LONGLONG video_ticks(void)
{
    return g_all_ticks;
}

/* A plane's size: the colours' are half the others'. */
static void plane_size(const VideoBuffers *b, int plane, uint32_t *w, uint32_t *h)
{
    int colour = plane == 1 || plane == 2;
    *w = colour ? b->c_width : b->y_width;
    *h = colour ? b->c_height : b->y_height;
}

/* One picture's planes copied from one set of buffers to another of the same size (a plane either lacks is passed
 * over: the game's textures could not be locked, on a lost device). */
static void copy_picture(VideoBuffers *to, const VideoBuffers *from, uint32_t frame)
{
    for (int p = 0; p < VIDEO_PLANES; p++) {
        const VideoPlane *s = &from->frames[frame][p];
        VideoPlane *d = &to->frames[frame][p];
        if (!s->buffer || !d->buffer)
            continue;
        uint32_t w, h;
        plane_size(from, p, &w, &h);
        /* Whole where the rows follow each other alike; row by row otherwise (a texture's rows may be further apart). */
        if (s->pitch == d->pitch) {
            memcpy(d->buffer, s->buffer, (size_t)s->pitch * (h - 1) + w);
        } else {
            for (uint32_t y = 0; y < h; y++)
                memcpy(d->buffer + (size_t)d->pitch * y, s->buffer + (size_t)s->pitch * y, w);
        }
    }
}

/* ------------------------------------------------------------------------------------------------ the textures */

/* A dynamic texture of one plane's size: one kept from a video closed, or a new one (NULL: the device makes none). */
static IDirect3DTexture9 *texture_take(IDirect3DDevice9 *dev, uint32_t w, uint32_t h)
{
    for (int i = 0; i < SPARES; i++)
        if (g_spare[i].t && g_spare[i].w == w && g_spare[i].h == h) {
            IDirect3DTexture9 *t = g_spare[i].t;
            g_spare[i].t = NULL;
            return t;
        }
    IDirect3DTexture9 *t = NULL;
    return SUCCEEDED(IDirect3DDevice9_CreateTexture(dev, w, h, 1, D3DUSAGE_DYNAMIC, D3DFMT_A8, D3DPOOL_DEFAULT, &t, NULL))
               ? t : NULL;
}

static void texture_give(IDirect3DTexture9 *t, uint32_t w, uint32_t h)
{
    if (!t)
        return;
    for (int i = 0; i < SPARES; i++)
        if (!g_spare[i].t) {
            g_spare[i].t = t;
            g_spare[i].w = w;
            g_spare[i].h = h;
            return;
        }
    IDirect3DTexture9_Release(t);
}

/* One picture of ours into a set of textures: written whole, so with a lock that takes fresh memory (`discard`) where the
 * textures are ours. 0 when a texture could not be locked (a lost device). */
static int textures_fill(const VideoBuffers *from, uint32_t frame, IDirect3DTexture9 **set, DWORD discard)
{
    int done = 1;
    for (int p = 0; p < VIDEO_PLANES; p++) {
        const VideoPlane *s = &from->frames[frame][p];
        D3DLOCKED_RECT lr;
        if (!s->buffer || !set[p])
            continue;
        if (FAILED(IDirect3DTexture9_LockRect(set[p], 0, &lr, NULL, discard))) {
            done = 0;
            continue;
        }
        uint32_t w, h;
        plane_size(from, p, &w, &h);
        for (uint32_t y = 0; y < h; y++)
            memcpy((BYTE *)lr.pBits + (ptrdiff_t)lr.Pitch * (ptrdiff_t)y, s->buffer + (size_t)s->pitch * y, w);
        IDirect3DTexture9_UnlockRect(set[p], 0);
    }
    return done;
}

static void copy_planes(const PlaneCopy *c)
{
    for (int p = 0; p < VIDEO_PLANES; p++)
        for (uint32_t y = 0; c[p].locked && y < c[p].h; y++)
            memcpy(c[p].to + c[p].to_pitch * (ptrdiff_t)y, c[p].from + (size_t)c[p].from_pitch * y, c[p].w);
}

static DWORD WINAPI copy_thread(void *arg)
{
    (void)arg;
    /* For as long as the game runs. */
    for (LONG taken = 0;; taken++) {
        WaitForSingleObject(g_copy_wake, INFINITE);
        Film *f = g_copies[taken % COPIES];
        LONGLONG from = ticks_now();
        copy_planes(f->copies);
        /* Another thread's than the one that says it: in one go. */
        InterlockedExchangeAdd(&g_copied, (LONG)(ticks_now() - from));
        /* Its planes written before it says so. */
        InterlockedExchange(&f->copying, 0);
    }
    return 0;
}

/* The thread that copies, started when first needed; whether it runs. */
static int copy_thread_runs(void)
{
    if (!g_copy_runs) {
        g_copy_wake = CreateSemaphoreA(NULL, 0, COPIES, NULL);
        HANDLE t = g_copy_wake ? CreateThread(NULL, 0, copy_thread, NULL, 0, NULL) : NULL;
        g_copy_runs = t ? 1 : -1;
        if (t)
            CloseHandle(t);
        else
            ingame_log("video: no thread for the videos' pictures: copied between the game's frames");
    }
    return g_copy_runs > 0;
}

/* The picture made ahead on its way into the set not shown: its textures locked here, their memory written on the thread
 * for it, let go of in fill_ends. Nothing begun when one of them could not be locked (a lost device). */
static void fill_begins(Film *f)
{
    uint32_t frame = f->ours.current;
    int all = 1;
    memset(f->copies, 0, sizeof f->copies);
    for (int p = 0; p < VIDEO_PLANES && all; p++) {
        const VideoPlane *s = &f->ours.frames[frame][p];
        IDirect3DTexture9 *t = f->own[frame][p];
        D3DLOCKED_RECT lr;
        if (!s->buffer || !t)
            continue;
        if (FAILED(IDirect3DTexture9_LockRect(t, 0, &lr, NULL, D3DLOCK_DISCARD))) {
            all = 0;
            continue;
        }
        PlaneCopy *c = &f->copies[p];
        plane_size(&f->ours, p, &c->w, &c->h);
        c->from = s->buffer;
        c->from_pitch = s->pitch;
        c->to = lr.pBits;
        c->to_pitch = lr.Pitch;
        c->locked = t;
    }
    if (!all) {
        for (int p = 0; p < VIDEO_PLANES; p++)
            if (f->copies[p].locked)
                IDirect3DTexture9_UnlockRect(f->copies[p].locked, 0);
        return;
    }
    f->filling = 1;
    g_filling++;
    if (copy_thread_runs()) {
        InterlockedExchange(&f->copying, 1);
        g_copies[g_copies_put++ % COPIES] = f;
        ReleaseSemaphore(g_copy_wake, 1, NULL);
    } else {
        copy_planes(f->copies);
    }
}

/* The textures of a picture copied let go of; `wait`: the copy's end waited for (else nothing done while it goes on). */
static void fill_ends(Film *f, int wait)
{
    if (!f->filling)
        return;
    while (InterlockedCompareExchange(&f->copying, 0, 0)) {
        if (!wait)
            return;
        SwitchToThread();
    }
    for (int p = 0; p < VIDEO_PLANES; p++)
        if (f->copies[p].locked)
            IDirect3DTexture9_UnlockRect(f->copies[p].locked, 0);
    f->filling = 0;
    f->filled = 1;
    g_filling--;
}

/* Our textures into the game's record, the picture shown in them; the game's own kept (its textures are let go of by now,
 * their memory put away). Left with the game's own when the device makes none of this kind. */
static void textures_ours(Film *f)
{
    VideoRecord *r = (VideoRecord *)f->theirs;
    IDirect3DDevice9 *dev = NULL;
    if (!r->sets[0].planes[0] || FAILED(IDirect3DTexture9_GetDevice(r->sets[0].planes[0], &dev)))
        return;
    int all = 1;
    for (int i = 0; i < 2; i++)
        for (int p = 0; p < VIDEO_PLANES; p++) {
            uint32_t w, h;
            plane_size(&f->ours, p, &w, &h);
            f->own[i][p] = NULL;
            if (!f->ours.frames[i][p].buffer)
                continue;
            f->own[i][p] = r->sets[i].planes[p] ? texture_take(dev, w, h) : NULL;
            all &= f->own[i][p] != NULL;
        }
    IDirect3DDevice9_Release(dev);
    if (!all || !textures_fill(&f->ours, f->ours.current, f->own[f->ours.current], D3DLOCK_DISCARD)) {
        for (int i = 0; i < 2; i++)
            for (int p = 0; p < VIDEO_PLANES; p++) {
                uint32_t w, h;
                plane_size(&f->ours, p, &w, &h);
                texture_give(f->own[i][p], w, h);
                f->own[i][p] = NULL;
            }
        /* Tried once for a video (a lost device answers so too: its next reset has it tried again). */
        f->no_textures = 1;
        return;
    }
    for (int i = 0; i < 2; i++)
        for (int p = 0; p < VIDEO_PLANES; p++) {
            if (!f->own[i][p])
                continue;
            /* The game lets go of what its record holds when it closes the video: one hold of ours each for that. */
            IDirect3DTexture9_AddRef(f->own[i][p]);
            f->kept[i][p] = r->sets[i].planes[p];
            r->sets[i].planes[p] = f->own[i][p];
        }
    f->ours_shown = 1;
}

/* The game's own textures back in its record where it still holds ours, else let go of as the game would have done; ours
 * kept for the next video, or let go of (`keep` 0). */
static void textures_back(Film *f, int keep)
{
    if (!f->ours_shown)
        return;
    fill_ends(f, 1);
    VideoRecord *r = (VideoRecord *)f->theirs;
    for (int i = 0; i < 2; i++)
        for (int p = 0; p < VIDEO_PLANES; p++) {
            IDirect3DTexture9 *t = f->own[i][p];
            if (!t)
                continue;
            if (r->sets[i].planes[p] == t) {
                r->sets[i].planes[p] = f->kept[i][p];
                IDirect3DTexture9_Release(t);
            } else {
                IDirect3DTexture9_Release(f->kept[i][p]);
            }
            uint32_t w, h;
            plane_size(&f->ours, p, &w, &h);
            if (keep)
                texture_give(t, w, h);
            else
                IDirect3DTexture9_Release(t);
            f->own[i][p] = f->kept[i][p] = NULL;
        }
    f->ours_shown = f->filled = 0;
}

void video_before_reset(void)
{
    for (int i = 0; i < FILMS; i++) {
        Film *f = &g_films[i];
        f->no_textures = 0;
        if (!f->video || !f->ours_shown)
            continue;
        /* The picture shown into the game's own (kept through a reset), for a video that stands still after it. */
        textures_fill(&f->ours, f->theirs->current, f->kept[f->theirs->current], 0);
        textures_back(f, 0);
    }
    for (int i = 0; i < SPARES; i++)
        if (g_spare[i].t) {
            IDirect3DTexture9_Release(g_spare[i].t);
            g_spare[i].t = NULL;
        }
}

/* The video whose record this is, when its textures are ours (the game's own thread, as the frames' decoding is). */
static Film *film_shown(const VideoRecord *record)
{
    for (int i = 0; i < FILMS; i++)
        if (g_films[i].ours_shown && (const VideoRecord *)g_films[i].theirs == record)
            return &g_films[i];
    return NULL;
}

void __cdecl video_lock(VideoRecord *record)
{
    /* Ours are written when there is a picture for them. */
    if (!film_shown(record))
        g_lock(record);
}

void __cdecl video_unlock(IDirect3DDevice9 *dev, VideoRecord *record, void *video)
{
    if (!film_shown(record))
        g_unlock(dev, record, video);
}

/* ------------------------------------------------------------------------------------------------ the decoding */

/* Whether the game's buffers are the ones expected: two pictures, each with its brightness and its colours at hand
 * (locked), of a size a picture has. */
static int buffers_known(const VideoBuffers *b)
{
    if (b->total != 2 || b->current > 1 || !b->y_width || !b->y_height || !b->c_width || !b->c_height ||
        b->y_width > SIDE_MOST || b->y_height > SIDE_MOST || b->c_width > b->y_width || b->c_height > b->y_height)
        return 0;
    for (int f = 0; f < 2; f++)
        for (int p = 0; p < VIDEO_PLANES; p++) {
            uint32_t w, h;
            plane_size(b, p, &w, &h);
            const VideoPlane *at = &b->frames[f][p];
            /* The transparency only where the video has it. */
            if ((p < 3 && !at->buffer) || (at->buffer && at->pitch < w))
                return 0;
        }
    return 1;
}

/* A pair of Bink's threads, started when first asked for; whether it runs. */
static int threads_run(int pair)
{
    if (!g_threads[pair]) {
        g_threads[pair] = g_real.start_thread(2 * pair, NULL) && g_real.start_thread(2 * pair + 1, NULL) ? 1 : -1;
        if (g_threads[pair] < 0)
            ingame_log("video: Bink's threads %d and %d would not start", 2 * pair, 2 * pair + 1);
        else if (!pair)
            ingame_log("video: the videos' frames decoded ahead, on Bink's own threads");
    }
    return g_threads[pair] > 0;
}

/* The video's frames from now on made in our own memory: both pictures as the game's buffers have them now (the next is
 * made from the last), and Bink turned to ours. 0 when it stays as the client has it. */
static int take_over(Film *f)
{
    if (!buffers_known(f->theirs) || !threads_run(0))
        return 0;
    VideoBuffers b = *f->theirs;
    size_t size = 0, at[2][VIDEO_PLANES];
    /* Where each plane goes, one after the other, each plane's rows and its start on ROW_ALIGN. */
    for (int i = 0; i < 2; i++)
        for (int p = 0; p < VIDEO_PLANES; p++) {
            uint32_t w, h;
            plane_size(&b, p, &w, &h);
            at[i][p] = size;
            if (!b.frames[i][p].buffer)
                continue;
            b.frames[i][p].pitch = (w + ROW_ALIGN - 1) / ROW_ALIGN * ROW_ALIGN;
            size += (size_t)b.frames[i][p].pitch * h;
        }
    BYTE *memory = VirtualAlloc(NULL, size, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!memory)
        return 0;
    for (int i = 0; i < 2; i++)
        for (int p = 0; p < VIDEO_PLANES; p++)
            if (b.frames[i][p].buffer)
                b.frames[i][p].buffer = memory + at[i][p];
    f->ours = b;
    f->memory = memory;
    copy_picture(&f->ours, f->theirs, 0);
    copy_picture(&f->ours, f->theirs, 1);
    g_real.use_buffers(f->video, &f->ours);
    return 1;
}

/* The frame the video stands at handed to a free pair of Bink's threads, if there is one. */
static void begin_frame(Film *f)
{
    for (int pair = 0; pair < PAIRS; pair++) {
        if (g_taken[pair] || !threads_run(pair))
            continue;
        for (int i = 0; i < 3; i++)
            f->was[i] = f->video[WORDS[i]];
        if (g_real.start_frame(f->video, 2 * pair, 2 * pair + 1)) {
            f->under_way = g_taken[pair] = 1;
            f->pair = pair;
            g_under_way++;
        }
        return;
    }
}

/* The frame under way is no longer: its threads free for another. */
static void end_frame(Film *f)
{
    f->under_way = g_taken[f->pair] = 0;
    g_under_way--;
}

/* The frame under way waited for; 0 when it never came. */
static int finish(Film *f)
{
    int tries = 0;
    while (!g_real.wait_frame(f->video, 100000)) {
        if (++tries < LOST_AFTER)
            continue;
        /* Bink's threads are long done with it (a frame takes a few milliseconds), and nothing of it is in the video's
         * words: its marks for a frame under way cleared, so it decodes again, and these two threads not asked again. */
        f->video[VIDEO_WORD_THREADS] = f->video[VIDEO_WORD_THREADS + 1] = 0;
        g_threads[f->pair] = -1;
        ingame_log("video: a frame lost on Bink's threads %d and %d: made on the game's frame, and those two left", 2 * f->pair,
                   2 * f->pair + 1);
        end_frame(f);
        return 0;
    }
    end_frame(f);
    return 1;
}

/* A frame waited for before the game asked for it: Bink counts it as played then, which the game has not asked for (it
 * reads that count for the video's time). Its words put back as before that frame, until it is shown. */
static void hide_frame(Film *f)
{
    for (int i = 0; i < 3; i++) {
        f->now[i] = f->video[WORDS[i]];
        f->video[WORDS[i]] = f->was[i];
    }
    f->made = 1;
    f->filled = 0;
}

void video_between(void)
{
    if ((!g_under_way && !g_filling) || g_thread != GetCurrentThreadId())
        return;
    for (int i = 0; i < FILMS; i++) {
        Film *f = &g_films[i];
        LONGLONG from = ticks_now();
        if (f->filling) {
            fill_ends(f, 0);
            g_counts.unlocked += ticks_now() - from;
        } else if (f->under_way && f->ours_shown) {
            /* Asked, not waited for: a frame still being made goes into its textures after a later frame of the game's. */
            if (g_real.wait_frame(f->video, 0)) {
                end_frame(f);
                hide_frame(f);
                fill_begins(f);
                g_counts.locked += ticks_now() - from;
            } else {
                g_counts.next += ticks_now() - from;
            }
        }
    }
}

void WINAPI video_use_buffers(void *video, VideoBuffers *buffers)
{
    Film *f = g_ahead_on && video && buffers ? film_of(video, 1) : NULL;
    if (f)
        f->theirs = buffers;
    /* Bink keeps ours once the video is taken over. */
    if (!f || !f->memory)
        g_real.use_buffers(video, buffers);
}

/* The game's next frame of the video into its buffers. */
static int show_frame(Film *f, LONGLONG from)
{
    int r = 0;
    if (f->made) {
        /* Made and waited for already: counted as played now. */
        for (int i = 0; i < 3; i++)
            f->video[WORDS[i]] = f->now[i];
        g_counts.ahead++;
    } else if (f->under_way && finish(f)) {
        g_counts.ahead++;
        g_counts.waited += ticks_now() - from;
    } else {
        r = g_real.do_frame(f->video);
    }
    /* The picture just made, where Bink's own decoding would have put it: the same of the two textures, and its number
     * beside them (the game draws the texture that number says). */
    fill_ends(f, 1);
    if (!f->ours_shown)
        copy_picture(f->theirs, &f->ours, f->ours.current);
    else if (!f->filled)
        textures_fill(&f->ours, f->ours.current, f->own[f->ours.current], D3DLOCK_DISCARD);
    f->made = f->filled = 0;
    f->theirs->current = f->ours.current;
    return r;
}

int WINAPI video_do_frame(void *video)
{
    LONGLONG from = ticks_now();
    Film *f = g_ahead_on ? film_of(video, 0) : NULL;
    int r;
    if (f && f->theirs && !f->left) {
        /* Its first frame is made as the client makes it (while its song loads); from the second it plays. */
        if (!f->memory && f->decoded > 0 && !take_over(f))
            f->left = 1;
        if (f->memory && !g_thread)
            g_thread = GetCurrentThreadId();
        f->decoded++;
    }
    r = f && f->memory ? show_frame(f, from) : g_real.do_frame(video);
    LONGLONG took = ticks_now() - from;
    g_counts.frames++;
    g_counts.ticks += took;
    g_all_ticks += took;
    if (took > g_counts.longest)
        g_counts.longest = took;
    return r;
}

void WINAPI video_next_frame(void *video)
{
    LONGLONG from = ticks_now();
    g_real.next_frame(video);
    Film *f = g_ahead_on ? film_of(video, 0) : NULL;
    /* The frame the video now stands at, handed to Bink's threads at once: due in a video frame's time. Only for the
     * thread the videos play on (Bink's waits are not made for two at once). */
    int playing = f && f->memory && g_thread == GetCurrentThreadId();
    if (playing && !f->under_way && !f->made && !f->video[VIDEO_WORD_ERROR])
        begin_frame(f);
    /* Its textures ours from here on: the game has let go of its own (while it leaves pictures out it steps on with them
     * locked, their memory in its buffers: then at the next). */
    if (playing && g_lock && !f->ours_shown && !f->no_textures && !f->theirs->frames[0][0].buffer)
        textures_ours(f);
    LONGLONG took = ticks_now() - from;
    g_counts.next += took;
    g_all_ticks += took;
}

void WINAPI video_go_to(void *video, uint32_t frame, int32_t flags)
{
    Film *f = g_ahead_on ? film_of(video, 0) : NULL;
    if (f && f->under_way) {
        /* Bink goes nowhere while a frame is under way. */
        if (finish(f))
            hide_frame(f);
    }
    if (f && f->made) {
        /* As if that frame had never been begun: Bink's words are as before it already, and the picture before it is whole
         * still (a frame goes into the other buffer) and the last one again. Wherever the video goes, the frame there is
         * decoded when the game asks for it. */
        fill_ends(f, 1);
        f->made = f->filled = 0;
        f->ours.current ^= 1;
    }
    g_real.go_to(video, frame, flags);
}

void WINAPI video_close(void *video)
{
    Film *f = g_ahead_on ? film_of(video, 0) : NULL;
    if (f && f->under_way)
        finish(f);
    if (f)
        fill_ends(f, 1);
    g_real.close(video);
    if (f) {
        BYTE *memory = f->memory;
        /* The game has let go of its record's textures by now: ours kept for the next video. */
        textures_back(f, 1);
        /* Its place free for another video (Bink may open the next at the same address). */
        hold_places();
        memset(f, 0, sizeof *f);
        free_places();
        if (memory)
            VirtualFree(memory, 0, MEM_RELEASE);
    }
}

/* The build of Bink the client came with (1.9h): its link time and its size in memory. */
#define BINK_STAMP 0x48473dc5
#define BINK_IMAGE 0x37000

/* The client's two steps around a decoded frame, in the build measured: its calls of them, each with the code it stands
 * in (the record's address pushed, the call, the stack put back), and the steps themselves. */
#define LOCK_FROM 0x00701d96
#define LOCK_CALL 0x00701d9d
#define LOCK_FN 0x00700eb0
#define UNLOCK_FROM 0x00701e30
#define UNLOCK_CALL 0x00701e44
#define UNLOCK_FN 0x00700d80
static const BYTE LOCK_BYTES[15] = {0x8b, 0x55, 0xfc, 0x83, 0xc2, 0x08, 0x52, 0xe8,
                                    0x0e, 0xf1, 0xff, 0xff, 0x83, 0xc4, 0x04};
static const BYTE UNLOCK_BYTES[28] = {0x8b, 0x55, 0xfc, 0x8b, 0x02, 0x50, 0x8b, 0x4d, 0xfc, 0x83, 0xc1, 0x08, 0x51, 0x8b,
                                      0x55, 0xfc, 0x8b, 0x42, 0x04, 0x50, 0xe8, 0x37, 0xef, 0xff, 0xff, 0x83, 0xc4, 0x0c};
/* The start of the lock's own work: where in the record it finds the sets of textures (0x78) and the buffers (0x18). */
#define LOCK_WORK 0x00700ed7
static const BYTE LOCK_WORK_BYTES[18] = {0x8b, 0x45, 0x08, 0x83, 0xc0, 0x78, 0x89, 0x45, 0xfc,
                                         0x8b, 0x4d, 0x08, 0x83, 0xc1, 0x18, 0x89, 0x4d, 0xf8};
/* The record's places, as that code has them. */
_Static_assert(offsetof(VideoRecord, sets) == 0x78 && offsetof(VideoRecord, buffers.frames) == 0x18 &&
               sizeof ((VideoRecord *)0)->sets[0] == 0x20, "the game's record of a video's pictures");

/* Whether `n` bytes at `at` are the client's code as measured (a client laid out otherwise may have nothing there). */
static int code_is(ULONG_PTR at, const BYTE *bytes, size_t n)
{
    MEMORY_BASIC_INFORMATION info;
    return VirtualQuery((void *)at, &info, sizeof info) && info.State == MEM_COMMIT &&
           !(info.Protect & (PAGE_NOACCESS | PAGE_GUARD)) && (ULONG_PTR)info.BaseAddress + info.RegionSize >= at + n &&
           !memcmp((void *)at, bytes, n);
}

/* The call at `at` turned to `to` (its distance from the next instruction); 0 when it could not be written. */
static int turn_call(ULONG_PTR at, void *to)
{
    LONG rel = (LONG)((ULONG_PTR)to - (at + 5));
    DWORD old;
    if (!VirtualProtect((void *)at, 5, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    memcpy((BYTE *)at + 1, &rel, 4);
    VirtualProtect((void *)at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)at, 5);
    return 1;
}

/* Both calls turned, or neither: a video locked by one way and let go of by the other would stay locked. */
static void turn_textures(void)
{
    if (!code_is(LOCK_FROM, LOCK_BYTES, sizeof LOCK_BYTES) || !code_is(UNLOCK_FROM, UNLOCK_BYTES, sizeof UNLOCK_BYTES) ||
        !code_is(LOCK_WORK, LOCK_WORK_BYTES, sizeof LOCK_WORK_BYTES)) {
        ingame_log("video: the client is not the build measured: the videos' textures stay its own");
        return;
    }
    /* The steps to go on to before either call comes here. */
    video_use_textures((VideoLock)LOCK_FN, (VideoUnlock)UNLOCK_FN);
    if (!turn_call(LOCK_CALL, (void *)video_lock)) {
        video_use_textures(NULL, NULL);
    } else if (!turn_call(UNLOCK_CALL, (void *)video_unlock)) {
        turn_call(LOCK_CALL, (void *)LOCK_FN);
        video_use_textures(NULL, NULL);
    }
}

int video_attach(HMODULE game)
{
    HMODULE bink = GetModuleHandleA("binkw32.dll");
    if (!game || !bink)
        return 0;
    const BYTE *base = (const BYTE *)bink;
    const IMAGE_NT_HEADERS *nt = (const IMAGE_NT_HEADERS *)(base + ((const IMAGE_DOS_HEADER *)base)->e_lfanew);
    if (nt->FileHeader.TimeDateStamp != BINK_STAMP || nt->OptionalHeader.SizeOfImage != BINK_IMAGE) {
        ingame_log("video: not the build of Bink measured: the videos decoded on the game's frame, as the client does");
        return 0;
    }
    /* Each call by its exported name (one missing: nothing is turned), then the game's slot turned to ours. */
    VideoCalls real;
    memset(&real, 0, sizeof real);
    const struct {
        const char *name;
        void **real;
        void *ours;
    } calls[] = {
        {"_BinkDoFrame@4", (void **)&real.do_frame, (void *)video_do_frame},
        {"_BinkNextFrame@4", (void **)&real.next_frame, (void *)video_next_frame},
        {"_BinkGoto@12", (void **)&real.go_to, (void *)video_go_to},
        {"_BinkClose@4", (void **)&real.close, (void *)video_close},
        {"_BinkRegisterFrameBuffers@8", (void **)&real.use_buffers, (void *)video_use_buffers},
        {"_BinkStartAsyncThread@8", (void **)&real.start_thread, NULL},
        {"_BinkDoFrameAsync@12", (void **)&real.start_frame, NULL},
        {"_BinkDoFrameAsyncWait@8", (void **)&real.wait_frame, NULL},
    };
    for (size_t i = 0; i < sizeof calls / sizeof *calls; i++) {
        *calls[i].real = (void *)GetProcAddress(bink, calls[i].name);
        if (!*calls[i].real)
            return 0;
    }
    /* Measuring only (OPENDMT3_VIDEO=game): the videos decoded on the game's frame, timed. */
    char value[8];
    DWORD got = GetEnvironmentVariableA("OPENDMT3_VIDEO", value, sizeof value);
    int ahead = !(got > 0 && got < sizeof value && !lstrcmpiA(value, "game"));
    video_use(&real, ahead);
    if (ahead)
        turn_textures();
    int turned = 0;
    for (size_t i = 0; i < sizeof calls / sizeof *calls; i++)
        if (calls[i].ours)
            turned += ingame_patch_imports(game, *calls[i].real, calls[i].ours);
    return turned;
}

void video_summary(double frequency)
{
    VideoCounts c = video_counts();
    if (c.frames)
        ingame_log("video: %ld frames decoded, %ld of them ahead of time; %.2f ms of the game's frame each (longest %.2f, "
                   "%.2f waited for), %.2f ms to step to the next; their textures %.2f to lock, %.2f copied on a thread of "
                   "their own, %.2f let go of", c.frames, c.ahead,
                   (double)c.ticks * 1000.0 / frequency / c.frames, (double)c.longest * 1000.0 / frequency,
                   (double)c.waited * 1000.0 / frequency / c.frames, (double)c.next * 1000.0 / frequency / c.frames,
                   (double)c.locked * 1000.0 / frequency / c.frames, (double)c.copied * 1000.0 / frequency / c.frames,
                   (double)c.unlocked * 1000.0 / frequency / c.frames);
}
