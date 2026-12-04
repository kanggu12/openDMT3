/*
 * The game's judgement line, as sums (line.c follows it in the game): the score clock the game's score player keeps,
 * and where that clock puts the line. No Windows calls: the native tests run every one.
 *
 * The score player counts a song in ticks. Its clock is the system's interrupt time (100 ns units), not the frames:
 * at each frame's update it takes the time passed since its last one off the time left to the next tick, and adds a
 * tick (and one tick's length) for as long as that is 0 or less. A tick's length comes from the chart's tempo, which
 * the chart's own events change after a frame's ticks are counted. The line sweeps one row in a fixed count of ticks,
 * the two rows in turn; its place along the row is the tick's place in the row, in the row's pixels, summed in floats
 * as the game sums it.
 */
#ifndef OPENDMT3_LINEMATH_H
#define OPENDMT3_LINEMATH_H

#include <stdint.h>

/* The score clock as the game's update left it at a frame (the score player's own fields, read by line.c). */
typedef struct ScoreClock {
    uint32_t tick;         /* the ticks counted since the song's start */
    double rem;            /* what is left to the next tick, in the clock's 100 ns units (above 0 after an update) */
    int64_t clock;         /* the interrupt time that update read, 100 ns units */
    double ms_per_tick;    /* one tick's length at the tempo then, in ms */
    int row_ticks;         /* the ticks of one row of the line's sweep */
    float width;           /* one row's width, in the game's pixels */
    double rem_ms_per_tick; /* the length of the tick under way (the one `rem` is left of), in ms, where it is not the
                             * tempo's: a tempo change the update reached takes effect after its count, from the next
                             * tick on (0: the tempo's own) */
} ScoreClock;

/* The tick the game's update would reach at interrupt time `at` from the clock `c`: the same steps as its own (the time
 * passed taken off what is left, then a tick and one tick's length added while that is 0 or less), with the tempo of
 * `c` throughout, as the game keeps it until its next update has counted its ticks. What is left to the tick after it
 * goes in *rem when rem is not NULL. A time before the clock's own reading counts no tick. */
uint32_t score_tick_at(const ScoreClock *c, int64_t at, double *rem);

/* The line's place along its row at `tick`, in the game's pixels: the tick's place in its row times the pixels a
 * tick, in floats, as the game sums it. */
float line_pos(const ScoreClock *c, uint32_t tick);

/* The row the line sweeps at `tick`: 0 or 1, in turn a row's ticks each. */
int line_row(const ScoreClock *c, uint32_t tick);

/* The sixteenth of its row the line is in at place `pos` (0 to 15 along a whole row), as the game finds it: the game
 * draws a second line in the other row while the line is in a row's last three sixteenths or its first two. */
int line_sixteenth(const ScoreClock *c, float pos);

/* How far the line moves along its rows from tick `from` to tick `to`, in the game's pixels: the ticks between times
 * the pixels a tick, the rows taken one after the other (a negative count when `to` is before `from`). Each line the
 * game draws moves by this much with the ticks: one that sweeps to the right adds it, one drawn flipped takes it
 * off. */
double line_moved(const ScoreClock *c, uint32_t from, uint32_t to);

/* The score's count at interrupt time `at` from the clock `c`, not in whole ticks: the tick it is in and how far into
 * it, as the game's own tempo then counts (the whole ticks are those score_tick_at gives: the count's whole part,
 * never more). A time before the clock's own reading gives the count at the reading. The line drawn from it moves on
 * at every refresh, where the game's whole ticks step a tick and two in turn at 240 Hz. */
double score_count_at(const ScoreClock *c, int64_t at);

/* How far the line moves from count `from` to count `to` (not in whole ticks), in the game's pixels, as line_moved. */
double line_moved_by(const ScoreClock *c, double from, double to);

#endif
