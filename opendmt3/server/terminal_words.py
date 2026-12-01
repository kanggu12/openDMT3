"""The server's words at a terminal where its owner meets it first, in Korean (core/language.py says when): setup's
questions for the owner's account and what it says then, run's, start's and status' lines, the start's reasons when
it did not start, and the banner's names. Each Korean by its English as the code writes it (a format: its %s and %d in
the same order), in the site's own terms (web/strings.py); every other line of the command line stays English, as logs
and scripts read it. tests/server/test_standalone.py checks that each English the code asks for has its Korean here.
"""

KO = {
    # ---- run: refusals before anything listens, and the line under the banner of a run in a window.
    "the server already runs on this data folder (process %s): %s stop stops it":
        "이 데이터 폴더로 서버가 이미 실행 중입니다(프로세스 %s). 끄기: %s stop",
    "each part needs a port of its own: %s (%s setup --game-port/--web-port/--admin-port moves one)":
        "서버의 부분마다 포트가 따로 있어야 합니다: %s (%s setup --game-port/--web-port/--admin-port로 하나를 옮기세요)",
    "port %d is taken by another program: stop it, or choose other ports with %s setup "
    "--game-port/--web-port/--admin-port":
        "포트 %d: 다른 프로그램이 쓰고 있습니다. 그 프로그램을 끄거나 %s setup --game-port/--web-port/--admin-port로 "
        "다른 포트를 고르세요",
    "It runs while this window is open. To stop it: close the window, press Ctrl+C, or run %s stop.":
        "이 창이 열려 있는 동안 실행됩니다. 끄려면 창을 닫거나 Ctrl+C를 누르거나 %s stop을 실행하세요.",
    # ---- start: in the background, and why it did not start.
    "The server already runs (process %s).": "서버가 이미 실행 중입니다(프로세스 %s).",
    "It runs in the background (process %d): %s stop stops it, %s logs shows its log.":
        "백그라운드에서 실행 중입니다(프로세스 %d). 끄기: %s stop, 로그: %s logs",
    "The server did not start: %s": "서버를 시작하지 못했습니다: %s",
    "%s could not listen on %s:%d (%s): stop the program that holds the port, or choose other ports with %s setup "
    "--game-port/--web-port/--admin-port":
        "%s: %s:%d에서 연결을 받을 수 없습니다(%s). 그 포트를 쓰는 프로그램을 끄거나 %s setup "
        "--game-port/--web-port/--admin-port로 다른 포트를 고르세요",
    "the game server": "게임 서버",
    "the site": "사이트",
    "the admin pages": "관리 페이지",
    "a part of it": "서버의 한 부분",
    "this PC": "이 PC",
    "it did not answer within %d seconds, and its process was ended": "%d초 안에 응답하지 않아 프로세스를 끝냈습니다",
    "its process ended": "프로세스가 끝났습니다",
    # ---- status, and where the admin pages are (the last lines of a one-line install).
    "The server is not running (data in %s). %s start starts it.":
        "서버가 실행 중이 아닙니다(데이터: %s). 시작: %s start",
    "The server runs (process %s%s), version %s.": "서버가 실행 중입니다(프로세스 %s%s), 버전 %s.",
    ", in the background": ", 백그라운드",
    "Health: %s": "상태: %s",
    "ok": "정상",
    "the site does not answer": "사이트가 응답하지 않습니다",
    "Players: %s": "플레이어 사이트: %s",
    "On this PC: http://127.0.0.1:%s/": "이 PC에서: http://127.0.0.1:%s/",
    "The admin pages: off (%s setup --admin-port %d turns them on).":
        "관리 페이지: 꺼짐(켜기: %s setup --admin-port %d)",
    "The admin pages: https://%s:%d/ (through Caddy).": "관리 페이지: https://%s:%d/ (Caddy를 거쳐서)",
    "The admin pages: %s (this PC only).": "관리 페이지: %s (이 PC에서만)",
    "The admin pages: %s (other PCs too, at this PC's address on the network).":
        "관리 페이지: %s (다른 PC에서도, 이 PC의 네트워크 주소로)",
    "The admin pages: http://%s:%d/ (on this PC also %s).": "관리 페이지: http://%s:%d/ (이 PC에서는 %s도)",
    # ---- setup: the owner's account asked for at the terminal, and what it says after.
    "The owner's account, with the admin pages (Enter takes what is in brackets):":
        "운영자 계정을 만듭니다. 관리 페이지를 쓸 수 있습니다(Enter를 누르면 대괄호 안의 값을 씁니다):",
    "  ID [%s]: ": "  ID [%s]: ",
    "  password (6 to 16 letters or digits; empty: one is made): ":
        "  비밀번호(영문자와 숫자 6~16자, 비워 두면 만들어 줍니다): ",
    "  the same password again: ": "  비밀번호 한 번 더: ",
    "  the two passwords differ": "  두 비밀번호가 다릅니다",
    "accounts are there already: no first account is made (%s add-player makes one)":
        "계정이 이미 있어서 첫 계정을 만들지 않습니다(계정 만들기: %s add-player)",
    "The song list: %s catalog PATH reads it from your client data (a folder or an archive), or the admin pages' "
    "Song list.":
        "곡 목록: %s catalog PATH로 클라이언트 데이터(폴더나 압축 파일)에서 읽습니다. 관리 페이지의 곡 목록에서도 "
        "읽을 수 있습니다.",
    "The owner's account: %s setup --admin ID makes it here (its password printed), or start the server and open the "
    "admin pages, %s, on this PC.":
        "운영자 계정: 여기서 %s setup --admin ID로 만들거나(비밀번호는 화면에 나옵니다), 서버를 시작하고 이 PC에서 "
        "관리 페이지(%s)를 여세요.",
    # The account made (the server's own command line, as setup and add-player print it).
    "made %s, DJ name %s%s%s": "%s 계정을 만들었습니다: DJ 이름 %s%s%s",
    ", admin pages": ", 관리 페이지",
    ", password %s": ", 비밀번호 %s",
    # ---- the server's first start and its banner's names.
    "First start: open %s on this PC to make the owner's account.":
        "처음 시작: 이 PC에서 다음 주소를 열어 운영자 계정을 만드세요: %s",
    "Players": "플레이어",
    "This PC": "이 PC",
    "Admin": "관리",
    "Game": "게임",
}


def tr(english):
    """`english` in the language the system is shown in, read at each call (core/language.py): its Korean here when
    Korean, else the English as it is."""
    from opendmt3.core import language
    return language.Words(KO)(english)
