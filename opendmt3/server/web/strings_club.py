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
    # This week's ranking: its tab, its date line (the week's first day, a Monday on the server's clock), and an empty
    # week.
    "rankings.by.week": ("This week", "이번 주"),
    "rankings.week.from": ("From Monday, {month} {day}", "{month} {day}일 월요일부터"),
    "rankings.week.none": ("No cleared stage in this mode this week yet.",
                           "이번 주에는 이 모드에서 아직 클리어한 스테이지가 없습니다."),
    # The ranking by level (the service's DJ title ranking): its tab, its columns, and none yet.
    "rankings.levels": ("Level", "레벨"),
    "rankings.level": ("Level", "레벨"),
    "rankings.exp": ("EXP", "경험치"),
    "rankings.exp.n": ("{n} EXP", "경험치 {n}"),
    "rankings.levels.none": ("No DJ has experience yet.", "아직 경험치가 있는 DJ가 없습니다."),
    # Each song's podium on one pattern of a mode (the service's ranking by song): its view's tab, the patterns' tabs,
    # the places, a chart's level under a song, and a pattern nobody cleared.
    "rankings.by.songs": ("By song", "곡별"),
    "rankings.pattern": ("Pattern {n}", "패턴 {n}"),
    "rankings.place.1": ("1st", "1위"),
    "rankings.place.2": ("2nd", "2위"),
    "rankings.place.3": ("3rd", "3위"),
    "rankings.chart.level": ("Lv {level}", "Lv {level}"),
    "rankings.songs.none": ("No song cleared on this pattern yet.", "아직 이 패턴을 클리어한 곡이 없습니다."),
}

# The change log's lines of these changes (strings.CHANGES words them for a Korean reader), tried after the others.
CHANGES = ()
