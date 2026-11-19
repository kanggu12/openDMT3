/*
 * The game's frame recorded and drawn again (replay.c): the smooth line's sub-frames.
 *
 * Every entry of the game's device's method table is turned once: the calls a frame is drawn with are recorded as the
 * game makes them (their arguments, and what their pointers point at), from the end of one of the game's presents to
 * the start of the next; any other method the game calls in a frame leaves that frame unrecorded (it is counted, and
 * said once in the log), so only a frame whose every call is known is ever drawn again. The layer's own calls pass as
 * they are. Drawn again, the frame's calls go to the methods the game's went to (openDMT3's picture methods
 * included, told whose calls they are), the judgement line's quads moved along their rows when asked.
 */
#ifndef OPENDMT3_REPLAY_H
#define OPENDMT3_REPLAY_H

#include <windows.h>
#include <d3d9.h>

/* IDirect3DDevice9's methods, and with IDirect3DDevice9Ex's own. */
#define REPLAY_TABLE_9 119
#define REPLAY_TABLE_9EX 134

/* How far to move the line's quads when a frame is drawn again, in the game's pixels along x: those whose middle is
 * above `split_y` (the upper row) by `upper`, the others by `lower` (each row's own direction in its sign). */
typedef struct {
    double upper, lower;
    float split_y;
} ReplayMove;

/* What has been recorded since the game's device was made. */
typedef struct {
    long frames;           /* frames recorded */
    long whole;            /* of them, every call known and room enough */
    long other;            /* of them, a method the recorder does not know was called (no sub-frames) */
    long full;             /* of them, more than the room holds */
    int other_slot;        /* the table slot of the last such method (-1: none yet) */
    long calls;            /* the last frame's calls recorded */
    long line_draws;       /* the last frame's draws of the line's quads */
} ReplayCounts;

/* Turn the first `entries` entries of the device's table (REPLAY_TABLE_9 or _9EX), once; 1 when done. */
int replay_wrap(IDirect3DDevice9 *dev, int entries);
/* The layer's own code, from `lo` up to `hi`: calls returning there are not the game's. */
void replay_self(const void *lo, const void *hi);
/* A frame of the game's begins (the end of its present) and ends (the start of its next present). */
void replay_frame_start(void);
void replay_frame_end(void);
/* The frame's record let go of (before a reset of the device: it holds the frame's objects). */
void replay_drop(void);
/* The line panel's draw begins (1) and ends (0): the draws between are the line's (and its bar counts'). */
void replay_line(int inside);
/* Whether the last frame ended was recorded whole. */
int replay_whole(void);
/* Draw the last frame again on `dev` (its own calls, the line's quads moved by `move` unless NULL); 0 when it was not
 * recorded whole. */
int replay_run(IDirect3DDevice9 *dev, const ReplayMove *move);
ReplayCounts replay_counts(void);

#endif
