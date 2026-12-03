"""Results as the game sends them at a session's end, made up: a stage of 0x6E (47 bytes), a CLUB set of 0x71 (its part
past the player's number), a crew race's end (0x73, 0x72) and a cleared mission's (0x82), read back by the server's own
readers (opendmt3.server.messages, crew_messages), so made-up plays have every
mark a real one has. Used by the site's layout check (seed.py) and the unit tests."""

import struct

from opendmt3.server import crew_messages as cm
from opendmt3.server import grades, messages


# A chart's speed by its pattern, as every made-up song list here has it (POP's charts; a course of another is raced by nobody).
SPEEDS = {pattern: min(pattern, 2) for pattern in messages.PATTERNS}


def stage(mode, song, pattern, points, counts, combo, fever_bonus=0, combo_bonus=0):
    """A cleared stage as the server keeps it. counts: (break, miss, good, cool, max) notes."""
    missed, judged = counts[:2], counts[2:]
    # The game's seven: none, BREAK, MISS, GOOD, COOL, MAX, MAX during a fever (a third of them here).
    fever = judged[2] // 3
    seven = (0,) + tuple(missed) + tuple(judged[:2]) + (judged[2] - fever, fever)
    all_combo = not any(missed)
    perfect = all_combo and not any(judged[:2])
    rank = grades.grade(mode, points + fever_bonus + combo_bonus, seven)
    raw = bytearray(messages.RECORD_SIZE)
    struct.pack_into("<IBB", raw, 0, song, pattern, grades.ALL_COMBO if all_combo else grades.trophy(rank))
    # The speed the made-up song lists give the pattern, and no effects on.
    raw[6] = SPEEDS[pattern]
    struct.pack_into("<4h", raw, 31, -1, -1, -1, -1)
    struct.pack_into("<II", raw, 7, points, combo)
    struct.pack_into("<7H", raw, 15, *seven)
    raw[29], raw[30] = perfect, all_combo
    struct.pack_into("<II", raw, 39, fever_bonus, combo_bonus)
    return messages.stage_record(mode, bytes(raw))


def club_set(number, stages, combo, all_combo=False, perfect=False):
    """A cleared CLUB set as the server keeps it. stages: (song, pattern, score) each, in the order they were played."""
    raw = bytearray(messages.SET_RECORD_SIZE)
    struct.pack_into("<I", raw, 0, number)
    struct.pack_into("<I", raw, messages.SET_STAGES_AT, len(stages))
    raw[30], raw[31] = all_combo, perfect
    for i, (song, pattern, score) in enumerate(stages):
        struct.pack_into("<I", raw, 32 + 4 * i, song)
        raw[messages.SET_PATTERNS_AT + i] = pattern
        # Its points, then its FEVER BONUS and its MAX COMBO BONUS, which the score holds.
        for at, part in ((52, score - 9000), (68, 2000), (84, 7000)):
            struct.pack_into("<I", raw, at + 4 * i, part)
    struct.pack_into("<I", raw, 100, combo)
    return messages.set_record(bytes(raw))


def race(user, opponent, kind=cm.CREW_RACE, won=True, scores=(280000, 270000, 260000), theirs=(100, 200, 300), bonus=50):
    """A race's end as the game sends it."""
    msg = bytearray(49)
    msg[0] = 0x73 if kind == cm.CREW_RACE else 0x72
    struct.pack_into("<II3I3III", msg, 8, user, opponent, *scores, *theirs, bonus, 0)
    msg[48] = won
    return bytes(msg)


def cleared(user, number, kind=cm.CHALLENGE, points=800000, all_combo=False, perfect=False, combo=99):
    """A cleared mission's end as the game sends it."""
    msg = bytearray(72)
    msg[0] = 0x82
    struct.pack_into("<5I", msg, 12, user, 0, kind, number, 600)
    msg[48], msg[49] = perfect, all_combo
    # Its rank as the game takes it: by a stage's share of the score.
    struct.pack_into("<3I", msg, 60, grades._place(points // 3, grades.SCORES), points, combo)
    return bytes(msg)
