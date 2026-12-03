"""Errors that a person reads, and their words in English and Korean.

An error keeps its English sentence, str(e), which the command line, the API and the logs show. For the
launcher's windows and the site's pages it also carries a key into TEXT below and the values for the gaps, so a
reader who picked Korean reads it in Korean. An error with no key, or a key missing from TEXT (an API code newer
than this launcher), reads as its English sentence.
"""


class Worded(Exception):
    """An exception with an English sentence and, optionally, the key and values of its words in TEXT."""

    def __init__(self, message, key=None, **params):
        super().__init__(message)
        # The key picks the words; the params fill their {gaps}.
        self.key, self.params = key, params


# key -> (English, Korean). The English entry of an error raised here is the sentence the error itself carries (a
# test checks that every raise site matches), so English readers see the same text everywhere. The error.api
# entries are the launcher's own words for the server's error codes: the server's sentences are written for
# programs (they name API paths), not for players.
TEXT = {
    # The client data and the files the setup changes (game.GameError).
    "error.game.no_folder": ("no client data (the game's PC client and its files) at or below {path}",
                             "{path} 아래에 클라이언트 데이터(게임의 PC 클라이언트와 게임 파일)가 없습니다."),
    # What the client data's client is (game.Game.table): the cabinet's, or none that opens the game's files.
    "error.game.cabinet_client": ("The cabinet's client: does not work here, the PC client is needed.",
                                  "기체용 클라이언트: 여기서는 못 씁니다. PC 클라이언트가 필요합니다."),
    "error.game.no_table": ("The game's files cannot be opened with this client.",
                            "이 클라이언트로는 게임 파일을 열 수 없습니다."),
    "error.game.config": ("the file with the game's settings has no {name}",
                          "게임 설정이 든 파일에 {name} 파일이 없습니다."),
    "error.game.server_address": ("server address must be host:port, not {value!r}",
                                  "서버 주소는 host:port 꼴로 적습니다(받은 값: {value!r})."),
    "error.game.no_card_reader": ("openDMT3's card reader is not part of this build",
                                  "이 빌드에는 openDMT3 카드 리더가 들어 있지 않습니다."),
    # The song list, the jackets and the DJ cards read from the game's files (server/services/catalog.py, cards.py).
    "error.game.no_song_list": ("the game's files have no song list", "게임 파일에 곡 목록이 없습니다."),
    "error.game.damaged.songs": ("The file with the song list is damaged. Copy the client data again, or unpack the "
                                 "archive again.",
                                 "곡 목록이 든 파일이 손상됐습니다. 클라이언트 데이터를 다시 복사하거나 압축 파일을 다시 푸세요."),
    "error.game.damaged.jackets": ("The file with the jackets is damaged. Copy the client data again, or unpack the "
                                   "archive again.",
                                   "자켓이 든 파일이 손상됐습니다. 클라이언트 데이터를 다시 복사하거나 압축 파일을 다시 푸세요."),
    "error.game.damaged.cards": ("The file with the DJ cards is damaged. Copy the client data again, or unpack the "
                                 "archive again.",
                                 "DJ 카드가 든 파일이 손상됐습니다. 클라이언트 데이터를 다시 복사하거나 압축 파일을 다시 푸세요."),
    "error.game.no_jackets": ("the game's files have no jackets", "게임 파일에 자켓이 없습니다."),
    "error.game.no_file": ("the client data has no file this part is in", "클라이언트 데이터에 이 부분이 든 파일이 없습니다."),
    "error.game.permission": ("the game's files cannot be read by this user", "이 사용자는 게임 파일을 읽을 수 없습니다."),
    "error.game.damaged": ("One of the game's files is damaged. Copy the client data again, or unpack the archive again.",
                           "게임 파일 하나가 손상됐습니다. 클라이언트 데이터를 다시 복사하거나 압축 파일을 다시 푸세요."),
    "error.game.not_chosen": ("no client data chosen yet", "아직 클라이언트 데이터를 고르지 않았습니다."),
    "error.game.open_change": ("the game is open: close it before changing its files",
                               "게임이 열려 있습니다. 게임 파일을 바꾸기 전에 게임을 닫아 주세요."),
    "error.game.another_play": ("Another openDMT3 is getting the game ready or playing it. Wait until that game closes.",
                                "다른 openDMT3가 게임을 준비하거나 플레이하고 있습니다. 그 게임이 닫힐 때까지 기다리세요."),
    "error.game.needs_host": ("playing on this PC needs the built-in server",
                              "이 PC에서 플레이하려면 내장 서버가 필요합니다."),
    "error.game.open_restore": ("the game is open: close it before putting its files back",
                                "게임이 열려 있습니다. 파일을 되돌리기 전에 게임을 닫아 주세요."),
    "error.game.original_missing": ("the original of {path} is not in backup\\ any more",
                                    "backup에 {path}의 원본이 더는 없습니다."),
    # The records page on this PC's site (launcher.actions.records_link).
    "error.records.mode": ("the records page is for playing on this PC",
                           "기록 페이지는 이 PC에서 플레이할 때 씁니다."),
    "error.records.guest": ("choose a player first: a guest has no records page",
                            "먼저 플레이할 사람을 고르세요. 손님은 기록 페이지가 없습니다."),
    "error.records.no_site": ("this launcher cannot show the records page (its web libraries are missing)",
                              "이 런처는 기록 페이지를 띄울 수 없습니다(웹 라이브러리가 없습니다)."),
    "error.records.no_player": ("{login_id} is not a player on this PC", "이 PC에 없는 플레이어입니다: {login_id}"),
    "error.records.signin": ("sign in on the ONLINE page first", "먼저 ONLINE 페이지에서 로그인하세요."),
    "error.records.old_server": ("this server is too old for the RECORDS page",
                                 "이 서버는 RECORDS 페이지를 보여 주기에 너무 오래된 버전입니다."),
    "error.records.offline": ("records are kept when playing on this PC or on another server, not offline",
                              "기록은 이 PC나 다른 서버에서 플레이할 때 남습니다. 오프라인에서는 남지 않습니다."),
    # This PC's server's admin pages (launcher.actions.admin_link).
    "error.admin.no_site": ("this launcher cannot show the admin pages (its web libraries are missing)",
                            "이 런처는 관리 페이지를 띄울 수 없습니다(웹 라이브러리가 없습니다)."),
    "error.admin.no_player": ("add a player on this PC first: the admin pages are signed in to as one",
                              "먼저 이 PC에 플레이어를 추가하세요. 관리 페이지는 플레이어 계정으로 로그인합니다."),
    # Shortcuts and starting with Windows (client/shortcuts.py).
    "error.shortcut.installed": ("only the installed launcher on Windows can make this",
                                 "설치한 런처(Windows)에서만 만들 수 있습니다."),
    "error.shortcut.failed": ("Windows did not make the shortcut: {reason}", "Windows가 바로 가기를 만들지 못했습니다: {reason}"),
    # The command line's own (client/main.py).
    "error.cli.password": ("no password: give it on standard input", "비밀번호가 없습니다. 표준 입력으로 주세요."),
    "error.cli.no_server": ("connect to a server first (--server URL)", "먼저 서버에 연결하세요(--server URL)."),
    # Removing openDMT3 (client/leaving.py).
    "error.remove.still_changed": ("game files that did not go back: {n}; the note README-openDMT3.txt in the client "
                                   "data's backup folder names them",
                                   "게임 파일 {n}개가 원래대로 돌아가지 않았습니다. 클라이언트 데이터의 backup 폴더에 있는 "
                                   "README-openDMT3.txt에 적어 두었습니다."),
    # Accounts, on the launcher's Online page and the site's admin pages (services.accounts.AccountError).
    "error.account.id": ("an ID is 1 to {max} letters or digits (what the game's keypad can type)",
                         "ID는 영문자와 숫자로 1~{max}자입니다(게임 키패드로 입력할 수 있는 글자)."),
    "error.account.password": ("a password is {min} to {max} letters or digits",
                               "비밀번호는 영문자와 숫자로 {min}~{max}자입니다."),
    "error.account.dj": ("a DJ name is 1 to {max} characters", "DJ 이름은 1~{max}자입니다."),
    # The first run's form when another made the first account a moment before (forms sent at once).
    "error.account.not_first": ("the server has its first account already", "서버에 첫 계정이 이미 있습니다"),
    "error.account.taken": ("the ID {login_id} is taken", "이미 쓰이는 ID입니다: {login_id}"),
    # The server keeps an enabled admin: its last one is never disabled nor loses the rights (accounts.set_admin,
    # accounts.set_disabled), on the admin pages and through the API alike.
    "error.account.last_admin": ("the server needs an enabled admin, and {login_id} is the only one",
                                 "서버에는 활성화된 관리자가 있어야 하는데 {login_id} 한 명뿐입니다."),
    # The notice at the top of every page of the site (services.notice.NoticeError).
    "error.notice.long": ("a notice is one line of up to {max} characters", "공지는 {max}자까지 한 줄로 씁니다."),
    # The DJ card's choices (services.cards.CardError).
    "error.card.tables": ("the game's files have no DJ cards", "게임 파일에 DJ 카드가 없습니다."),
    "error.card.icon": ("there is no icon {number}", "그런 아이콘이 없습니다: {number}"),
    "error.card.skin": ("there is no note skin {number}", "그런 노트 스킨이 없습니다: {number}"),
    "error.card.plate": ("there is no plate {number}", "그런 플레이트가 없습니다: {number}"),
    "error.card.pattern": ("there is no plate pattern {number}", "그런 플레이트 패턴이 없습니다: {number}"),
    "error.card.comment": ("a comment is up to {max} characters", "코멘트는 {max}자까지 씁니다."),
    # An admin's control of a player, and a player's picture (services/players.py PlayerError).
    "error.player.unknown": ("no player with the ID {login_id}", "ID가 {login_id}인 플레이어가 없습니다."),
    "error.player.action": ("there is no change named {action}", "그런 변경은 없습니다: {action}"),
    "error.player.points": ("MAX points are 0 to {most}", "MAX 포인트는 0~{most}입니다."),
    "error.player.points.step": ("a change of MAX points is a whole number from -{most} to {most}, not 0",
                                 "MAX 포인트 변경은 -{most}~{most} 사이의 0이 아닌 정수입니다."),
    "error.player.levels": ("the server has no table of levels yet",
                            "서버에 아직 레벨 표가 없습니다. 클라이언트 데이터에서 곡 목록을 먼저 읽어 주세요."),
    "error.player.level": ("a level is 1 to {top}", "레벨은 1~{top}입니다."),
    "error.player.reason": ("a reason is 1 to {max} characters on one line", "사유는 한 줄로 1~{max}자입니다."),
    "error.player.picture.size": ("a picture is up to {mb} MB", "사진은 {mb}MB까지 올릴 수 있습니다."),
    "error.player.picture.kind": ("not a picture", "사진 파일이 아닙니다. PNG, JPEG, WebP, GIF를 올려 주세요."),
    "error.player.picture.pixels": ("a picture is up to {most} pixels in all", "사진은 모두 {most}픽셀까지입니다."),
    # A crew's change the rules refuse (server/services/crews.py), and a crew emblem the game has no picture for
    # (cards.py).
    "error.crew.name": ("a crew's name is 1 to {max} characters", "크루 이름은 1~{max}자입니다."),
    "error.crew.taken": ("the name {name} is taken", "이미 있는 크루 이름입니다: {name}"),
    "error.crew.unknown": ("no crew {crew}", "그런 크루가 없습니다: {crew}"),
    "error.crew.no_player": ("no DJ {player}", "그런 DJ가 없습니다: {player}"),
    "error.crew.you_in_crew": ("you are in a crew already", "이미 크루에 들어 있습니다."),
    "error.crew.in_crew": ("{dj} is in a crew already", "이미 크루에 들어 있는 DJ입니다: {dj}"),
    "error.crew.self": ("you cannot invite yourself", "자기 자신은 초대할 수 없습니다."),
    "error.crew.full": ("the crew is full ({most} members)", "크루가 꽉 찼습니다(정원 {most}명)."),
    "error.crew.declined": ("{dj} declined this crew's invite less than {days} days ago",
                            "{days}일 안에 이 크루의 초대를 거절한 DJ입니다: {dj}"),
    "error.crew.invited": ("{dj} is invited already", "이미 초대한 DJ입니다: {dj}"),
    "error.crew.pending": ("the crew has {most} invites waiting already", "답을 기다리는 초대가 이미 {most}개입니다."),
    "error.crew.no_invite": ("no invite from this crew", "이 크루의 초대가 없습니다."),
    "error.crew.no_crew": ("you are not in a crew", "들어 있는 크루가 없습니다."),
    "error.crew.not_in": ("you are not in this crew", "이 크루의 크루원이 아닙니다."),
    "error.crew.leader_leaves": ("the leader hands the crew over before leaving",
                                 "리더는 크루를 넘긴 뒤에 나갈 수 있습니다."),
    "error.crew.not_member": ("player {player} is not a member of this crew", "이 크루의 크루원이 아닙니다: {player}"),
    "error.crew.leader_removed": ("the leader cannot be removed", "리더는 내보낼 수 없습니다."),
    "error.crew.not_leader": ("only the crew's leader may do this", "크루 리더만 할 수 있습니다."),
    "error.crew.most": ("a crew holds 1 to {most} members, and not fewer than it has",
                        "크루 정원은 1~{most}명이고, 지금 크루원 수보다 적을 수 없습니다."),
    "error.crew.points": ("a change of crew points is a whole number from -{most} to {most}, not 0, and leaves the crew"
                          " at 0 or more",
                          "크루 포인트 변경은 -{most}~{most} 사이의 0이 아닌 정수이고, 크루 포인트가 0보다 적어지면 안 됩니다."),
    "error.crew.reason": ("a reason is 1 to {max} characters on one line", "사유는 한 줄로 1~{max}자입니다."),
    "error.crew.plate": ("there is no crew emblem plate {number}", "그런 크루 엠블럼 플레이트가 없습니다: {number}"),
    "error.crew.pattern": ("there is no crew emblem pattern {number}", "그런 크루 엠블럼 패턴이 없습니다: {number}"),
    # CREW CHALLENGE's sets and missions (services.missions.MissionError).
    "error.mission.kind": ("a set is of challenges, of special missions or of crew missions",
                           "세트는 챌린지, 스페셜, 크루 미션 가운데 하나입니다."),
    "error.mission.title": ("a title is one line of at most {max} letters, or {wide} of Hangul",
                            "제목은 한 줄로, 영문 {max}자나 한글 {wide}자까지입니다."),
    "error.mission.words": ("the game shows {lines} lines of words, each at most {max} letters or {wide} of Hangul, broken at"
                            " a space",
                            "게임은 설명을 {lines}줄까지 보여 줍니다. 한 줄은 영문 {max}자나 한글 {wide}자까지이고 띄어쓰기에서 바뀝니다."),
    "error.mission.level": ("a level is 1 to {top}", "레벨은 1~{top}입니다."),
    "error.mission.picture": ("a picture is 1 to {top}", "그림은 1~{top}입니다."),
    "error.mission.dates": ("a special set has a first and a last day, the last not before the first",
                            "스페셜 세트에는 첫날과 마지막 날이 있고, 마지막 날이 첫날보다 빠를 수 없습니다."),
    "error.mission.stages": ("a mission has three stages", "미션에는 스테이지가 세 개 있어야 합니다."),
    "error.mission.song": ("every stage is a song of the list with a chart in POP on its pattern",
                           "스테이지마다 그 패턴의 POP 채보가 있는 곡을 골라야 합니다."),
    "error.mission.effect": ("a stage takes one effect of each kind", "한 스테이지에 같은 종류의 이펙트는 하나만 넣습니다."),
    "error.mission.needs": ("what a mission needs is a score, a combo or judgements the game counts, each from 1",
                            "클리어 조건은 게임이 세는 스코어, 콤보, 판정 수이고 각각 1부터입니다."),
    "error.mission.needs_count": ("a mission needs at least one thing, a crew mission at most {most}",
                                  "클리어 조건은 하나 이상이고, 크루 미션은 {most}개까지입니다."),
    "error.mission.earns": ("a mission earns 0 to {most} MAX points and 0 to {crew} crew MAX points",
                            "보상은 MAX 포인트 0~{most}, 크루 MAX 포인트 0~{crew}입니다."),
    "error.mission.people": ("a crew mission is for 1 to {most} members", "크루 미션에 필요한 크루원은 1~{most}명입니다."),
    "error.mission.unknown": ("no such set or mission", "그런 세트나 미션이 없습니다."),
    "error.mission.built_in": ("the server makes this set by itself: copy it to change it",
                               "서버가 만든 세트입니다. 바꾸려면 복사하세요."),
    "error.mission.sets_most": ("a server has at most {most} sets of its own", "직접 만든 세트는 {most}개까지입니다."),
    "error.mission.missions_most": ("a set has at most {most} missions", "세트 하나에 미션은 {most}개까지입니다."),
    # The API's named tokens, on the Account page and through the API (services.tokens.TokenError).
    "error.token.name": ("a token's name is 1 to {max} characters on one line", "토큰 이름은 한 줄로 1~{max}자입니다."),
    "error.token.scope": ("a token's scope is read or write", "토큰 권한은 read 또는 write입니다."),
    "error.token.many": ("an account holds at most {most} tokens: revoke one first",
                         "계정마다 토큰은 {most}개까지입니다. 먼저 하나를 폐기하세요."),
    "error.token.unknown": ("no token {id} on this account", "이 계정에 그런 토큰이 없습니다: {id}"),
    "error.token.read_only": ("a read-only token makes GET calls only, and none of an admin's",
                              "읽기만 하는 토큰은 GET 호출만 하며 관리자의 호출은 하지 못합니다."),
    # Signing in through outside providers (server/services/identities.py IdentityError, invitations.py
    # InvitationError, signin.py SignInRefused).
    "error.identity.linked": ("that person of {provider} is linked to an account already",
                              "이 {provider} 사용자는 이미 다른 계정에 연결되어 있습니다."),
    "error.identity.unknown": ("no such way in on this account", "이 계정에 그런 로그인 방법이 없습니다."),
    "error.identity.last": ("this is the account's last way in", "이 계정의 마지막 로그인 방법입니다."),
    "error.invitation.note": ("an invitation's note is 1 to {most} characters on one line",
                              "초대 메모는 한 줄로 1~{most}자입니다."),
    "error.invitation.unknown": ("no open invitation {id}", "열려 있는 초대가 없습니다: {id}"),
    "error.signin.door": ("{provider} does not sign people in here", "여기서는 {provider} 로그인을 쓸 수 없습니다."),
    "error.signin.outside": ("{provider} has you in none of the groups this server takes",
                             "{provider} 계정이 이 서버가 받는 그룹에 속해 있지 않습니다."),
    # The right password, the directory not letting the account in now (services/signin.py _not_now).
    "error.signin.directory.password": ("{provider} asks you for a new password first: change it there, then sign "
                                        "in here", "{provider}에서 먼저 새 비밀번호를 정하라고 합니다. 그곳에서 바꾼 "
                                                   "다음 여기서 로그인하세요."),
    "error.signin.directory.locked": ("{provider} has your account locked for now: try again later",
                                      "{provider}에서 계정이 잠시 잠겨 있습니다. 나중에 다시 시도하세요."),
    "error.signin.directory.not_now": ("{provider} does not let your account sign in now: ask its admin",
                                       "{provider}에서 지금 이 계정의 로그인을 막고 있습니다. 그곳의 관리자에게 "
                                       "물어보세요."),
    "error.signin.invitation": ("this server takes people from {provider} by invitation",
                                "이 서버는 {provider} 사용자를 초대로만 받습니다."),
    "error.signin.closed": ("{provider} makes no accounts on this server",
                            "이 서버는 {provider} 사용자의 계정을 새로 만들지 않습니다."),
    "error.signin.held": ("an admin of this server lets you in first", "이 서버의 관리자가 승인하면 들어올 수 있습니다."),
    "error.signin.disabled": ("this account is disabled on this server", "이 서버에서 사용 중지된 계정입니다."),
    "error.signin.gone": ("the invitation is for an account that is gone", "초대에 적힌 계정이 삭제되었습니다."),
    "error.signin.used": ("the invitation has been used", "이미 사용한 초대입니다."),
    "error.signin.linked": ("you have an account on this server already", "이 서버에 이미 계정이 있습니다."),
    "error.signin.unreachable": ("the directory is not answering: try again in a minute",
                                 "디렉터리가 응답하지 않습니다. 1분 뒤에 다시 시도하세요."),
    # What a path on the server PC is, and the archives it opens (server/services/sources.py, SourceError).
    "error.source.nothing": ("This is not a folder or an archive holding client data.",
                             "클라이언트 데이터가 든 폴더나 압축 파일이 아닙니다."),
    "error.source.part": ("This is part of the client data. Choose the folder that holds all of it.",
                          "클라이언트 데이터의 일부입니다. 클라이언트 데이터가 모두 든 폴더를 고르세요."),
    "error.source.later_part": ("This is part {n} of a split archive. Put every part in one folder and choose the "
                                "first.",
                                "분할 압축의 {n}번째 조각입니다. 모든 조각을 한 폴더에 두고 첫 조각을 고르세요."),
    "error.source.missing_part": ("Part {n} of this split archive is missing. Put every part in one folder.",
                                  "분할 압축의 {n}번째 조각이 없습니다. 모든 조각을 한 폴더에 두세요."),
    "error.source.password": ("This archive has a password. Enter it.", "압축 파일에 암호가 걸려 있습니다. 암호를 넣으세요."),
    "error.source.wrong_password": ("That is not this archive's password. Enter it again.",
                                    "압축 파일의 암호가 아닙니다. 다시 넣으세요."),
    "error.source.damaged": ("This archive is damaged or not fully downloaded. Download it again.",
                             "압축 파일이 손상됐거나 덜 받아졌습니다. 다시 받으세요."),
    "error.source.entry": ("An entry in this archive cannot be taken: {name}",
                           "압축 파일 안의 항목을 받아들일 수 없습니다: {name}"),
    "error.source.stream": ("This archive says its size only at its end, where it cannot be checked first. Unpack it "
                            "with another program, then choose what came out.",
                            "이 압축 파일은 크기를 끝에만 적어 두어 미리 확인할 수 없습니다. 다른 프로그램으로 푼 뒤 나온 것을 "
                            "고르세요."),
    "error.source.no_7zip": ("Opening this archive needs 7-Zip on the server PC (the server's Docker image has it).",
                             "이 압축 파일을 열려면 서버 PC에 7-Zip이 있어야 합니다(서버의 Docker 이미지에는 들어 있습니다)."),
    "error.source.space": ("Not enough free space to take out what the server needs ({need} needed, {free} free).",
                           "서버에 필요한 파일을 꺼낼 공간이 모자랍니다(필요한 공간 {need}, 남은 공간 {free})."),
    "error.source.unreadable": ("This cannot be read by the server ({reason}).",
                                "서버가 읽을 수 없습니다({reason})."),
    # A song list the launcher saved, uploaded to the server or given to ./dmt3 catalog (songlist.SongListError).
    "error.songlist.not_ours": ("This is not a song list saved by openDMT3.", "openDMT3가 저장한 곡 목록이 아닙니다."),
    "error.songlist.newer": ("This song list was saved by a newer openDMT3 (format {format}; this server reads up to "
                             "{most}).",
                             "더 새 openDMT3가 저장한 곡 목록입니다(형식 {format}, 이 서버는 {most}까지 읽습니다)."),
    "error.songlist.entry": ("An entry in this song list cannot be taken: {name}",
                             "곡 목록 안의 항목을 받아들일 수 없습니다: {name}"),
    "error.songlist.too_large": ("an uploaded song list is at most {mb} MB", "올리는 곡 목록은 {mb} MB까지입니다."),
    "error.songlist.unpacked": ("This song list holds more than {mb} MB unpacked.",
                                "이 곡 목록은 풀면 {mb} MB가 넘습니다."),
    "error.songlist.entries": ("This song list holds more than {n} entries. Save it again in the launcher.",
                               "이 곡 목록은 항목이 {n}개가 넘습니다. 런처에서 다시 저장하세요."),
    "error.songlist.shape": ("The song list's {part} is not as openDMT3 saves it ({detail}).",
                             "곡 목록의 {part} 부분이 openDMT3가 저장한 꼴이 아닙니다({detail})."),
    "error.songlist.picture": ("A picture in this song list cannot be taken: {name} ({detail}).",
                               "곡 목록 안의 그림을 받아들일 수 없습니다: {name} ({detail})."),
    "error.songlist.counts": ("The song list does not hold what it says it holds ({detail}).",
                              "곡 목록에 든 것이 적힌 것과 다릅니다({detail})."),
    "error.songlist.damaged": ("This song list is damaged. Save it again in the launcher.",
                               "곡 목록이 손상됐습니다. 런처에서 다시 저장하세요."),
    "error.songlist.no_file": ("No song list came with the upload.", "올린 곡 목록이 없습니다."),
    "error.songlist.no_pillow": ("This server cannot check pictures: it has no Pillow.",
                                 "이 서버는 그림을 확인할 수 없습니다. Pillow가 없습니다."),
    # The database's backups (services.backups.BackupError).
    # A start whose settings name another database than the server's (server/switch.py).
    "error.switch.to_file": ("the players and plays are in {was} (the last run), and the settings now name the data "
                             "folder's SQLite file, which has none made since: set the database back. To leave that "
                             "database, download a backup, start a server on a new data folder and restore it there",
                             "플레이어와 플레이 기록은 {was}에 있는데(지난 실행), 설정은 데이터 폴더의 SQLite 파일을 가리킵니다. 그 "
                             "파일에는 그 뒤의 기록이 없습니다. 데이터베이스 설정을 되돌리세요. 그 데이터베이스를 떠나려면 백업을 "
                             "내려받고, 새 데이터 폴더로 서버를 시작해 복원하세요."),
    "error.switch.empty": ("the players and plays are in {was} (the last run), and {to}, which the settings now name, "
                           "has none: set the database back, or move the data there first with that database's own "
                           "tools. To start anew there without them, remove {file} from the data folder",
                           "플레이어와 플레이 기록은 {was}에 있는데(지난 실행), 설정이 가리키는 {to}에는 없습니다. 데이터베이스 설정을 "
                           "되돌리거나, 그 데이터베이스의 도구로 데이터를 먼저 옮기세요. 데이터 없이 거기서 새로 시작하려면 데이터 폴더의 "
                           "{file} 파일을 지우세요."),
    "error.backup.unknown": ("no backup named {name}", "그런 이름의 백업이 없습니다: {name}"),
    "error.backup.newer": ("{name} is from a newer openDMT3", "더 새 openDMT3에서 만든 백업입니다: {name}"),
    # A restore's or a reset's hold on the other services' writes, ended before the change was kept (backups.writes_held).
    "error.backup.hold_lost": ("the database server ended the connection that held the other changes off, so nothing "
                               "was changed: try again",
                               "다른 변경을 멈춰 두던 연결을 데이터베이스 서버가 끊어서 아무것도 바꾸지 않았습니다. "
                               "다시 시도하세요."),
    # A database file the admin uploads to the Backups tab, or through the API (backups.check_upload, too_large,
    # no_file).
    "error.backup.not_sqlite": ("the file is not an SQLite database", "SQLite 데이터베이스 파일이 아닙니다."),
    "error.backup.damaged": ("the file is damaged (SQLite's integrity check did not pass)",
                             "파일이 손상되었습니다(SQLite 무결성 검사를 통과하지 못했습니다)."),
    "error.backup.not_ours": ("the file is not an openDMT3 database: its tables are not this project's",
                              "openDMT3 데이터베이스가 아닙니다. 테이블이 이 프로젝트의 것과 다릅니다."),
    "error.backup.too_new": ("the file is from a newer openDMT3 (database version {version}; this server opens up to "
                             "{most})",
                             "더 새 openDMT3에서 만든 파일입니다(데이터베이스 버전 {version}, 이 서버는 {most}까지 엽니다)."),
    "error.backup.too_large": ("an uploaded backup is at most {mb} MB", "올리는 백업은 {mb} MB까지입니다."),
    "error.backup.no_file": ("no database file came with the upload", "올린 데이터베이스 파일이 없습니다."),
    # The server the launcher runs on this PC (launcher.hosting.HostingError).
    "error.host.timeout": ("the built-in server did not start within {seconds} seconds",
                           "내장 서버가 {seconds}초 안에 시작되지 않았습니다."),
    "error.host.db": ("the server's database cannot be opened", "서버 데이터베이스를 열 수 없습니다."),
    "error.host.db.newer": ("The server's database is from a newer openDMT3. Install the newer launcher again.",
                            "서버 데이터베이스가 더 새로운 openDMT3에서 만든 것입니다. 새 버전 런처를 다시 설치하세요."),
    "error.host.port": ("port {port} on this PC is taken; close the other server",
                        "이 PC의 {port}번 포트를 다른 프로그램이 쓰고 있습니다. 다른 서버를 닫아 주세요."),
    "error.host.ports": ("this PC has no free port for the built-in server",
                         "이 PC에 내장 서버가 쓸 빈 포트가 없습니다."),
    "error.host.listen": ("the built-in server cannot listen on port {port} of this PC",
                          "내장 서버가 이 PC의 {port}번 포트로 연결을 받을 수 없습니다."),
    # Another PC's server (launcher.remote.RemoteError).
    "error.remote.empty": ("type the server's address", "서버 주소를 입력해 주세요."),
    "error.remote.address": ("{address!r} is not an address", "주소로 읽을 수 없습니다: {address!r}"),
    "error.remote.unreachable": ("Cannot reach {base}. Check the address and the network.",
                                 "{base}에 연결할 수 없습니다. 주소와 네트워크를 확인하세요."),
    "error.remote.not_opendmt3": ("{base} is not an openDMT3 server", "openDMT3 서버가 아닙니다: {base}"),
    # Something answers at the address, but with no HTTP (the game's port typed for the site's).
    "error.remote.not_a_site": ("{base} answers, but not as a site does (it may be the game's port, not the site's)",
                                "{base}에서 응답이 오지만 사이트의 응답이 아닙니다(사이트 포트가 아니라 게임 포트일 수 "
                                "있습니다)"),
    "error.remote.unknown_host": ("Cannot find {host}. Check the address.", "{host} 서버를 찾을 수 없습니다. 주소를 확인하세요."),
    "error.remote.answered": ("the server answered {status}", "서버가 {status} 오류로 답했습니다."),
    "error.remote.not_an_answer": ("{base} did not answer as an openDMT3 server does",
                                   "{base}의 응답이 openDMT3 서버의 응답이 아닙니다."),
    "error.api.wrong_sign_in": ("That ID and password do not match an account.", "ID 또는 비밀번호가 맞지 않습니다."),
    "error.api.held": ("An admin of this server lets you in first.", "이 서버의 관리자가 승인하면 들어올 수 있습니다."),
    "error.api.outside": ("Your account there is in none of the groups this server takes.",
                          "공급자 계정이 이 서버가 받는 그룹에 속해 있지 않습니다."),
    "error.api.provider_unreachable": ("The directory is not answering. Try again in a minute.",
                                       "디렉터리가 응답하지 않습니다. 1분 뒤에 다시 시도하세요."),
    "error.api.wrong_code": ("The sign-in in the browser did not go through. Start it again.",
                             "브라우저 로그인이 완료되지 않았습니다. 다시 시작하세요."),
    "error.api.denied": ("The sign-in was denied.", "로그인을 거절했습니다."),
    "error.api.expired": ("The code is past its time. Ask for a new one.", "코드의 유효 시간이 지났습니다. 새 코드를 받으세요."),
    "error.api.too_many_tries": ("Too many sign-ins from this PC, or too many wrong passwords for this ID. Wait a few "
                                 "minutes and try again.",
                                 "이 PC에서 로그인을 너무 많이 했거나 이 ID로 틀린 비밀번호가 너무 많았습니다. 몇 분 "
                                 "뒤에 다시 시도하세요."),
    "error.api.sign_in": ("The server no longer takes your sign-in. Sign in again.",
                          "서버가 로그인을 더 받지 않습니다. 다시 로그인해 주세요."),
    "error.api.unknown_player": ("This server has no such player.", "이 서버에 그런 플레이어가 없습니다."),
    # A banned account's right password (the server's 403 banned): the ban's reason, as the admin wrote it.
    "error.api.banned": ("This account is banned on this server. The reason: {reason}",
                         "이 서버에서 이용이 정지된 계정입니다. 사유: {reason}"),
    "error.api.admin_only": ("Only an admin of this server can send it a song list.",
                             "이 서버의 관리자만 곡 목록을 보낼 수 있습니다."),
    "error.api.too_large": ("The song list is larger than this server takes.", "곡 목록이 이 서버가 받는 크기보다 큽니다."),
    "error.api.busy": ("The server is importing a song list already. Send it again in a moment.",
                       "서버가 이미 곡 목록을 가져오는 중입니다. 잠시 뒤에 다시 보내세요."),
    # A caller past its share of the server's work (the server's 429 too_many_requests): in the player's language.
    "error.api.too_many_requests": ("The server is busy with calls from this PC. Try again in a moment.",
                                    "서버가 이 PC의 요청으로 바쁩니다. 잠시 뒤에 다시 시도하세요."),
    # Help, Repair and --repair (client/repair.py).
    "error.repair.not_installed": ("repair works in the launcher installed by the openDMT3 installer",
                                   "복구는 openDMT3 설치 프로그램으로 설치한 런처에서 됩니다."),
    "error.repair.no_package": (
        "the installed package is not on this PC (run the openDMT3 installer again and choose Repair)",
        "설치된 패키지가 이 PC에 없습니다. openDMT3 설치 프로그램을 다시 실행해 복구를 고르세요."),
    "error.repair.package": (
        "the installed package cannot be read (run the openDMT3 installer again and choose Repair)",
        "설치된 패키지를 읽을 수 없습니다. openDMT3 설치 프로그램을 다시 실행해 복구를 고르세요."),
    # An update whose package lacks the project's signature (client/updates.py).
    "error.update.unsigned": ("the update to {version} is not signed by the openDMT3 project. It was not installed",
                              "{version} 업데이트에 openDMT3 프로젝트의 서명이 없습니다. 설치하지 않았습니다."),
    # An update that could not be fetched: no answer, a file cut short, no room (client/updates.py).
    "error.update.download": ("The update to {version} could not be downloaded. Check the connection and try again.",
                              "{version} 업데이트를 내려받지 못했습니다. 연결을 확인하고 다시 해 보세요."),
}


def say(error, language="en"):
    """What `error` says in `language` ("en" or "ko"), as a sentence for a window or a page: the English sentences
    (written for logs and the command line, in lower case and with no full stop) start with a capital there and
    end with a full stop, as the sentences around them do."""
    words = TEXT.get(getattr(error, "key", None))
    if words is None and isinstance(error, OSError) and error.strerror:
        # The system's reason and the file it is about, as written: not Python's "[Errno 13] ..." with each backslash
        # doubled (the system writes the reason in the language Windows is shown in).
        if error.filename:
            return sentence("%s: %s" % (error.strerror, error.filename))
        return closed(sentence(error.strerror), {})
    if words is None:
        # No key, or one this build has no words for: the error's own sentence, which may end with anything.
        return sentence(str(error))
    english, korean = words
    params = getattr(error, "params", {})
    # A missing Korean entry falls back to English, as everywhere else.
    text = (korean if language == "ko" and korean else english).format(**params)
    return closed(sentence(text), params)


def closed(text, params):
    """`text` with a full stop, unless it has its own end or ends with one of its values: after an address, a
    name or a path a full stop would read as part of it."""
    if not text or text[-1] in ".!?:":
        return text
    if any(text.endswith(shown) for value in params.values() for shown in (str(value), repr(value)) if shown):
        return text
    last = text.rsplit(" ", 1)[-1]
    if "\\" in last or "/" in last:
        # It ends with a path or an address of its own.
        return text
    return text + "."


def sentence(text):
    """A capital at the start, unless the first word is an address or a name that is written in lower case."""
    first = text.split(" ", 1)[0]
    if not text[:1].islower() or "://" in first or first.startswith("openDMT3"):
        return text
    return text[0].upper() + text[1:]
