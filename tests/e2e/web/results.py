"""Results as the game sends them at a session's end, made up: a stage of 0x6E (47 bytes) and a CLUB set of 0x71 (its
part past the player's number), read back by the server's own reader (opendmt3.server.messages), so made-up plays have
every mark a real one has. Used by the site's layout check (seed.py) and the unit tests."""

import struct

from opendmt3.server import grades, messages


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
    # A speed of the song list's, and no effects on.
    raw[6] = 1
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
