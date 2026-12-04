/*
 * The game's background videos decoded ahead of time, off its own frame (video.c).
 */
#ifndef OPENDMT3_VIDEO_H
#define OPENDMT3_VIDEO_H

#include <windows.h>

/* One plane of a picture in Bink's frame buffers: whether there is one, its memory, the bytes from a row to the next. */
typedef struct {
    int32_t allocate;
    BYTE *buffer;
    uint32_t pitch;
} VideoPlane;

/* The planes of a picture, in Bink's order: brightness, red, blue, and the picture's own transparency. */
#define VIDEO_PLANES 4

/* Bink's frame buffers as the game keeps them (BINKFRAMEBUFFERS of Bink 1.9): two pictures, each made from the one
 * before it, and the number of the one last made. */
typedef struct {
    int32_t total;
    uint32_t y_width, y_height; /* the brightness' and the transparency's size */
    uint32_t c_width, c_height; /* the two colours' size */
    uint32_t current;           /* the picture last made: the next goes into the other */
    VideoPlane frames[2][VIDEO_PLANES];
} VideoBuffers;

struct IDirect3DDevice9;
struct IDirect3DTexture9;

/* The game's record of a video's pictures: Bink's frame buffers, then the textures each is locked into (a set a picture,
 * a third unused), each set with its planes' sizes in bytes first. The game draws the set the buffers' `current` says. */
typedef struct {
    VideoBuffers buffers;
    struct {
        uint32_t bytes[VIDEO_PLANES];
        struct IDirect3DTexture9 *planes[VIDEO_PLANES];
    } sets[3];
} VideoRecord;

/* The game's own two steps around a decoded frame: every texture of a record locked, their memory into its buffers, and
 * let go of again. */
typedef void(__cdecl *VideoLock)(VideoRecord *record);
typedef void(__cdecl *VideoUnlock)(struct IDirect3DDevice9 *dev, VideoRecord *record, void *video);

/* Words of an open video (Bink's own structure, in the build measured). */
#define VIDEO_WORD_LAST 4      /* the frame last decoded, as Bink says it */
#define VIDEO_WORD_ERROR 7     /* not 0: its file could not be read on */
#define VIDEO_WORD_THREADS 0x3c /* two words: not 0 while a frame is under way on one of Bink's threads */
#define VIDEO_WORD_PLAYED 0xad /* the frames decoded since it was opened, which the game reads for the video's time */
#define VIDEO_WORD_MADE 0xc8   /* the frame last decoded, as Bink goes by (it decodes no frame twice running) */

/* Bink's calls, as its library exports them. */
typedef struct {
    int(WINAPI *do_frame)(void *video);
    void(WINAPI *next_frame)(void *video);
    void(WINAPI *go_to)(void *video, uint32_t frame, int32_t flags);
    void(WINAPI *close)(void *video);
    void(WINAPI *use_buffers)(void *video, VideoBuffers *buffers);
    /* Bink's own decoding on threads of its own: a thread started, a frame handed to two of them, waited for. */
    int(WINAPI *start_thread)(int32_t thread, const void *param);
    int(WINAPI *start_frame)(void *video, int32_t thread_a, int32_t thread_b);
    int(WINAPI *wait_frame)(void *video, int32_t microseconds);
} VideoCalls;

/* Bink's calls to go on to, and whether frames are decoded ahead (0: each on the game's own frame, as the client does,
 * only timed). Everything kept is forgotten (the native tests start again with it). */
void video_use(const VideoCalls *real, int ahead);

/* The game's two steps to go on to for a video whose textures are still its own (NULL: its textures are always its own,
 * as in a client other than the one measured). */
void video_use_textures(VideoLock lock, VideoUnlock unlock);

/* At the end of each present: a frame made ahead goes into its textures from here, between two of the game's frames (its
 * copy on a thread of its own). */
void video_between(void);
/* Before a device's reset: every texture of ours let go of, the game's own in their place with the picture shown. */
void video_before_reset(void);

/* What the game's calls are turned to. */
void __cdecl video_lock(VideoRecord *record);
void __cdecl video_unlock(struct IDirect3DDevice9 *dev, VideoRecord *record, void *video);
int WINAPI video_do_frame(void *video);
void WINAPI video_next_frame(void *video);
void WINAPI video_go_to(void *video, uint32_t frame, int32_t flags);
void WINAPI video_close(void *video);
void WINAPI video_use_buffers(void *video, VideoBuffers *buffers);

/* What was decoded since the last time asked: the frames, those made ahead of time, the counter's ticks they took of
 * the game's own thread (all, the longest), the ticks of it waited for a frame not ready, the ticks of the step to the
 * next frame, and those of the frames' way into their textures: locked, copied (on the thread for it) and let go of. */
typedef struct {
    long frames, ahead;
    LONGLONG ticks, longest, waited, next, locked, copied, unlocked;
} VideoCounts;
VideoCounts video_counts(void);
/* All the ticks since the start they took of the game's thread (a frame's part of them: measuring). */
LONGLONG video_ticks(void);

/* Turn the game's calls to Bink to ours, when its Bink is the build measured; how many were turned. */
int video_attach(HMODULE game);
/* The counts since the last time into the log, when a video played (the counter's ticks a second). */
void video_summary(double frequency);

#endif
