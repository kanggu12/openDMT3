/*
 * The game's judgement line, as sums (linemath.h): no Windows calls here, so the native tests check each one.
 *
 * Each sum is made in the order the game's own code makes it, and each value the game stores is stored here too
 * (volatile), so that in the game's own thread, where Direct3D has set the processor's floating point to its own
 * precision, the same numbers come out as the game's.
 */
#include "linemath.h"

#include <math.h>
#include <stddef.h>

/* The most ticks counted one by one: a tick of a tenth of a millisecond over a ten-second gap (a hold, a stall). Past
 * that the count is one division (a tempo far beyond any chart's, or a gap of minutes). */
#define TICKS_ONE_BY_ONE 100000

uint32_t score_tick_at(const ScoreClock *c, int64_t at, double *rem)
{
    uint32_t tick = c->tick;
    /* What is left to the next tick, stored as the game stores it after each step. */
    volatile double left = c->rem;
    /* The time passed since the clock's own reading, taken off at once (the game's first step); none before it, since
     * the game's own next update comes after this one. */
    if (at > c->clock)
        left = left - (double)(at - c->clock);
    /* One tick's length in the clock's units: ms times 10000, as the game multiplies it at each tick. */
    volatile double step = c->ms_per_tick * 10000.0;
    /* A tick of no length (no tempo read yet): the game would count for ever; nothing is counted here. */
    if (!(step > 0.0)) {
        if (rem)
            *rem = left;
        return tick;
    }
    /* A gap of more ticks than are counted one by one: all but the last few at once (the remainder they leave is the
     * sum's, which can differ from the game's own by a rounding, never by a tick's worth). */
    if (-left > step * TICKS_ONE_BY_ONE) {
        double whole = (double)(int64_t)(-left / step);
        tick += (uint32_t)whole;
        left = left + whole * step;
    }
    /* The game's own loop: while nothing is left (0 or less), a tick and one tick's length more. */
    while (left <= 0.0) {
        tick++;
        left = step + left;
    }
    if (rem)
        *rem = left;
    return tick;
}

float line_pos(const ScoreClock *c, uint32_t tick)
{
    /* No row (the score player not set up): nowhere along it. */
    if (c->row_ticks <= 0)
        return 0.0f;
    /* The tick as a float (the game loads it as a 64-bit whole number and stores it in a float). */
    volatile float t = (float)tick;
    /* The pixels a tick: the row's width over its ticks, stored as a float. */
    volatile float scale = (float)((double)c->width / (double)c->row_ticks);
    /* The rows before this one: the tick over a row's ticks, cut to a whole number (toward zero). */
    int64_t rows = (int64_t)((double)t / (double)c->row_ticks);
    /* Their ticks, in 32 bits as the game multiplies them. */
    int32_t before = (int32_t)((uint32_t)rows * (uint32_t)c->row_ticks);
    /* The tick's place in its row, stored as a float, then times the pixels a tick. */
    volatile float in_row = (float)((double)t - (double)before);
    volatile float pos = (float)((double)in_row * (double)scale);
    return pos;
}

int line_row(const ScoreClock *c, uint32_t tick)
{
    if (c->row_ticks <= 0)
        return 0;
    /* The rows before this one, odd or even (the game's own division is of signed numbers). */
    int32_t rows = (int32_t)tick / c->row_ticks;
    return rows % 2 != 0;
}

int line_sixteenth(const ScoreClock *c, float pos)
{
    /* A sixteenth of the row in whole pixels (the game cuts the width over 16 to a whole number). */
    int cell = (int)(c->width / 16.0f);
    if (cell <= 0)
        return 0;
    /* The place over that, cut to a whole number. */
    return (int)((double)pos / (double)cell);
}

double line_moved(const ScoreClock *c, uint32_t from, uint32_t to)
{
    if (c->row_ticks <= 0)
        return 0.0;
    /* The pixels a tick, as line_pos stores it, so a move within a row is the difference of its two places. */
    volatile float scale = (float)((double)c->width / (double)c->row_ticks);
    return (double)((int64_t)to - (int64_t)from) * (double)scale;
}

double score_count_at(const ScoreClock *c, int64_t at)
{
    /* One tick's length in the clock's units; no tempo (a tick of nothing or of no end): the count as it is. */
    double each = c->ms_per_tick * 10000.0;
    if (!(each > 0) || each == INFINITY)
        return (double)c->tick;
    /* The tick under way is as long as it was when it began: a tempo change the update reached counts from the next
     * tick on (the game adds a tick's new length only as it counts one). */
    double first = c->rem_ms_per_tick > 0 ? c->rem_ms_per_tick * 10000.0 : each;
    /* What is left to the next tick at `at`: the next tick comes when it reaches 0, a whole tick after that the one
     * after; before it, the part of the tick under way gone by is what is not left of it (at its own length), after it
     * the ticks of the tempo's length gone by. */
    double passed = at > c->clock ? (double)(at - c->clock) : 0.0;
    double left = c->rem - passed;
    double count = (double)c->tick + 1.0 - left / (left > 0 ? first : each);
    /* Never past the whole ticks' own count plus less than one (the sum's rounding kept inside it). */
    uint32_t whole = score_tick_at(c, at > c->clock ? at : c->clock, NULL);
    if (count < (double)whole)
        count = (double)whole;
    if (count >= (double)whole + 1.0)
        count = nextafter((double)whole + 1.0, 0.0);
    return count;
}

double line_moved_by(const ScoreClock *c, double from, double to)
{
    /* The pixels a tick as line_pos and line_moved store them, the rows one after the other as line_moved takes
     * them. */
    if (c->row_ticks <= 0)
        return 0.0;
    volatile float scale = (float)((double)c->width / (double)c->row_ticks);
    return (to - from) * (double)scale;
}
