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
    # The member card on My account: its number, since when, and the move to a new card (the service's card transfer).
    "me.card_number": ("Member card", "회원 카드"),
    "me.card_number.label": ("Card number", "카드 번호"),
    "me.card_number.since": ("Since {when}", "{when}부터"),
    "me.card_number.made": ("Since the account was made", "계정을 만든 때부터"),
    "me.card_move": ("Move to a new card", "새 카드로 옮기기"),
    "me.card_move.ask": ("Move to a new card?", "새 카드로 옮길까요?"),
    "me.card_move.detail": ("The card ending {end} stops logging in at once. The launcher takes the new card at its "
                            "next PLAY; your records, DJ card and MAX points stay.",
                            "끝자리가 {end}인 카드로는 바로 로그인할 수 없게 됩니다. 런처는 다음 PLAY 때 새 카드를 받고, "
                            "기록과 DJ 카드, MAX 포인트는 그대로입니다."),
    "me.card_move.done": ("Moved to the card ending {end}.", "끝자리가 {end}인 새 카드로 옮겼습니다."),
    # The admin's page of a player: the card's facts, its move, and the cards it moved off.
    "player.danger.card": ("The card ending {end} stops logging in; their launcher takes the new one at its next PLAY.",
                           "끝자리가 {end}인 카드로는 로그인할 수 없게 되고, 런처는 다음 PLAY 때 새 카드를 받습니다."),
    "player.card_move": ("New card", "새 카드"),
    "player.card_move.ask": ("Move {login_id} to a new card?", "{login_id}의 카드를 새 카드로 바꿀까요?"),
    "player.card_move.done": ("Moved {login_id} to the card ending {end}.",
                              "{login_id}의 카드를 끝자리가 {end}인 새 카드로 바꿨습니다."),
    "player.old_cards": ("Old cards", "지난 카드"),
    "player.old_cards.card": ("Card", "카드"),
    "player.old_cards.used": ("Used", "쓴 기간"),
    "player.old_cards.why": ("Why", "까닭"),
    "player.old_cards.by": ("By", "누가"),
    "player.old_cards.tried": ("Tried at a cabinet", "기체에서 시도"),
    "player.old_cards.why.moved": ("Moved by the player", "플레이어가 옮김"),
    "player.old_cards.why.password": ("A new password", "새 비밀번호"),
    "player.old_cards.why.admin": ("Moved by an admin", "관리자가 옮김"),
    "player.old_cards.tried.n": ("{n} times, last {when} from {address}", "{n}번, 마지막 {when}, {address}"),
    "player.old_cards.tried.one": ("Once, {when} from {address}", "1번, {when}, {address}"),
    "player.old_cards.tried.none": ("Never", "없음"),
    # The Song list card's count of the crew emblems, after the DJ cards' (when the client data has them).
    "data.count.crews": ("; crew emblems: {plates} plates, {patterns} patterns",
                         "; 크루 엠블럼: 플레이트 {plates}개, 패턴 {patterns}개"),
    # The change log's line of a move to a new card (its English shape is what the server keeps).
    "log.change.account.card_moved": ("moved {0} to a new card: ...{1} to ...{2}",
                                      "{0}의 카드를 새 카드로 바꿨습니다(...{1} → ...{2})"),
    # The crews' lines (services/crews.py), each naming the crew and the player by their login ID.
    "log.change.crew.made": ("made the crew {0}", "크루 만듦: {0}"),
    "log.change.crew.renamed": ("renamed the crew {0} to {1}", "크루 이름 바꿈: {0} → {1}"),
    "log.change.crew.emblem": ("changed the emblem of the crew {0}", "크루 엠블럼 바꿈: {0}"),
    "log.change.crew.most": ("let the crew {0} hold {1} members", "크루 정원 {1}명으로 정함: {0}"),
    "log.change.crew.invited": ("invited {0} to the crew {1}", "크루 {1}: {0} 초대"),
    "log.change.crew.invite_back": ("took back the invite of {0} to the crew {1}", "크루 {1}: {0} 초대 취소"),
    "log.change.crew.joined": ("{0} joined the crew {1}", "크루 {1}: {0} 가입"),
    "log.change.crew.declined": ("{0} declined the invite of the crew {1}", "크루 {1}: {0} 초대 거절"),
    "log.change.crew.left": ("{0} left the crew {1}", "크루 {1}: {0} 나감"),
    "log.change.crew.removed": ("took {0} out of the crew {1}", "크루 {1}: {0} 내보냄"),
    "log.change.crew.leader": ("made {0} the leader of the crew {1}", "크루 {1}: {0}에게 리더 넘김"),
    "log.change.crew.disbanded": ("disbanded the crew {0}", "크루 해체: {0}"),
    "log.change.crew.points.gave": ("gave {0} crew points to the crew {1}: {2}", "크루 {1}에 크루 포인트 {0} 더함: {2}"),
    "log.change.crew.points.took": ("took {0} crew points from the crew {1}: {2}", "크루 {1}의 크루 포인트 {0} 뺌: {2}"),
}

# The change log's lines of these changes (strings.CHANGES words them for a Korean reader), tried after the others.
CHANGES = ("log.change.account.card_moved", "log.change.crew.made", "log.change.crew.renamed",
           "log.change.crew.emblem", "log.change.crew.most", "log.change.crew.invited", "log.change.crew.invite_back",
           "log.change.crew.joined", "log.change.crew.declined", "log.change.crew.left", "log.change.crew.removed",
           "log.change.crew.leader", "log.change.crew.disbanded", "log.change.crew.points.gave",
           "log.change.crew.points.took")
