"""The site's words for what the Platinum Crew service gave its members' club, in English and Korean (strings.py takes
them into its table): the level's gauge, the week's and the level's rankings, the songs' podiums, the member card's
number and its move to a new card, and the crews. Kept apart so the pages' own words stay together; named for the
club, apart from strings_crew.py (the account area's, named after the work that made it).
"""

TEXT = {
    # The level's gauge: the way to the next level on the member card and on My account.
    "card.share": ("{share}% of the way to Lv {next}", "Lv {next}까지 {share}%"),
    "card.share.last": ("Lv {level}, the last level", "마지막 레벨 Lv {level}"),
    "profile.next": ("{n} EXP to Lv {next}", "Lv {next}까지 {n} EXP"),
    "profile.last": ("The last level", "마지막 레벨"),
}

# The change log's lines of these changes (strings.CHANGES words them for a Korean reader), tried after the others.
CHANGES = ()
