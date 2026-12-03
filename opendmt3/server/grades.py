"""The rank the game gives a cleared stage, the trophy and the marks beside it, as its result screen shows them.

A stage's rank comes from the game's own table (grade.csv, the same in every build known): in STAR by how well the
notes were judged, in whole per cent; in POP by the score; a CLUB set's by a quarter of its score, however many stages
it has. The game sends the judgements, the score with the two bonuses, the max combo and the trophy with the session's
results (messages.stage_results, messages.set_result), never the rank itself: the server works it out as the game does.
"""

# The ranks, best first: a stage's grade is its place here. F is a stage not cleared, which never reaches the server.
NAMES = ("S++", "S+", "S", "A++", "A+", "A", "B", "C", "F")
# The least each rank takes: the judgements' per cent in STAR, the score in the other modes.
ACCURACY = (99, 98, 95, 90, 85, 80, 70, 0)
SCORES = (295000, 290000, 285000, 280000, 270000, 260000, 220000, 0)
# Where each judgement is in a stage's seven counts (the game's own order): a note let go by is a BREAK or a MISS by
# the kind of note, a MAX during a fever is counted apart.
BREAK, MISS, GOOD, COOL, MAX, FEVER_MAX = 1, 2, 3, 4, 5, 6
# What a judgement is worth against a MAX, in twentieths (the game's 10, 9 and 8.5 of 10, as whole numbers).
WORTH = {MAX: 20, FEVER_MAX: 20, COOL: 18, GOOD: 17}
# The trophies the game puts on a chart's tile: none, then by the rank, then every note of it hit (all combo). A play
# whose every note was a MAX (the result screen's PERFECT PLAY, which the tile shows as an all combo) is kept apart.
NO_TROPHY, BRONZE, SILVER, GOLD, ALL_COMBO, PERFECT = range(6)
TROPHIES = (None, "bronze", "silver", "gold", "all_combo", "perfect_play")


def accuracy(counts):
    """How well a stage's notes were judged, in whole per cent (rounded down, as the game does); 0 without notes."""
    notes = sum(counts)
    if not notes:
        return 0
    return sum(counts[at] * worth for at, worth in WORTH.items()) * 100 // (notes * 20)


def grade(mode, score, counts):
    """A cleared stage's rank as its place in NAMES: by the judgements in STAR (mode 0), by the score elsewhere."""
    return _place(accuracy(counts), ACCURACY) if mode == 0 else _place(score, SCORES)


def set_grade(score):
    """A cleared CLUB set's rank as its place in NAMES: by a quarter of its score, as the game takes it."""
    return _place(score // 4, SCORES)


def _place(value, least):
    # The last rank takes anything (0), so there always is one.
    return next(place for place, need in enumerate(least) if value >= need)


def name(place):
    """A grade's letters ("S++"), or None for a play whose rank is not known."""
    return NAMES[place] if place is not None and 0 <= place < len(NAMES) else None


def trophy(place):
    """The trophy a rank earns: gold from S up, silver from A up, bronze for a B, none below."""
    return GOLD if place <= 2 else SILVER if place <= 5 else BRONZE if place == 6 else NO_TROPHY
