"""./dmt3 setup's words in the language the system is shown in (Korean, else English: opendmt3/core/language.py), for
the wizard (wizard.py) and the checks it shows (./dmt3's doctor). The English stays in their code as it is; this table
gives each its Korean, in the site's own terms. A paragraph the English breaks into lines by hand is one Korean
paragraph, which the page wraps at its own width (para). Hangul takes two columns of a terminal: columns, fit, pad and
wrap measure and cut text by the columns it takes. Plain Python, loaded by its path as the wizard is.
"""

import os
import re
import sys
import unicodedata

# This clone's top folder (this file is packaging/docker/wizard_words.py): its opendmt3 package is the server's own.
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def language():
    """"ko" when the system is shown in Korean, else "en", read as the server reads it (core/language.py)."""
    if ROOT not in sys.path:
        # The front door runs from this clone: its package is importable from its top folder.
        sys.path.insert(0, ROOT)
    from opendmt3.core import language as core
    return core.terminal()


def tr(english):
    """`english` in the system's language: its Korean here when Korean, else the English as it is."""
    return KO.get(english, english) if language() == "ko" else english


def para(*lines):
    """A paragraph whose English the code writes in lines (each a format, filled after; the Korean table keys it by
    them): its one paragraph in either language, wrapped by the page at its own width. Lines broken by hand for a
    terminal of 100 columns broke again in one of 80, a word or two left alone on a line; a line that goes on a list
    item's words keeps under them (wrap)."""
    if language() == "ko" and "\n".join(lines) in KO:
        return [KO["\n".join(lines)]]
    return [" ".join([lines[0]] + [line.strip() for line in lines[1:]])]


def columns(text):
    """How many columns a terminal gives `text`: two for each wide letter (Hangul), one for any other."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def fit(text, room):
    """`text` cut to at most `room` columns (a wide letter never split)."""
    out, used = [], 0
    for c in text:
        width = 2 if unicodedata.east_asian_width(c) in "WF" else 1
        if used + width > room:
            break
        out.append(c)
        used += width
    return "".join(out)


def tail(text, room):
    """The end of `text` that takes at most `room` columns (a long path shows its end, where the typing is)."""
    return fit(text[::-1], room)[::-1]


def pad(text, width):
    """`text` filled with spaces to `width` columns (as %-Ns does for letters of one column)."""
    return text + " " * max(0, width - columns(text))


def wrap(text, room):
    """`text` in lines of at most `room` columns, broken at spaces, a word longer than a line cut where it must be (as
    textwrap.wrap does it for letters of one column, without breaking at hyphens). Its own indent kept on its first
    line; a list item's later lines ("  1. ", "  - ") under its words."""
    body = text.lstrip(" ")
    lead = text[:len(text) - len(body)]
    item = re.match(r"(?:\d+\.|-) +", body)
    hang = " " * (len(lead) + (len(item.group(0)) if item else 0))
    lines, line = [], ""
    for word in body.split(" "):
        start = lead if not lines else hang
        candidate = (line + " " + word) if line else word
        if columns(start + candidate) <= room:
            line = candidate
            continue
        if line:
            lines.append(start + line)
            start = hang
        # A word wider than the line: its pieces, each a line's width.
        while columns(start + word) > room and columns(start) < room:
            piece = fit(word, room - columns(start))
            lines.append(start + piece)
            word = word[len(piece):]
            start = hang
        line = word
    if line or not lines:
        lines.append((lead if not lines else hang) + line)
    return lines


# The server's own lines of a song list's parts (catalog.line, printed by its --catalog and in a look's parts), in
# Korean as the site's Status page names them. The reason a part is missing comes as the server wrote it.
PARTS = [
    (re.compile(r"^song list: (\d+) songs$"), "곡 목록: 곡 {0}개"),
    (re.compile(r"^jackets: (\d+) of (\d+) songs$"), "자켓: 곡 {1}개 중 {0}개"),
    (re.compile(r"^DJ cards: (\d+) icons, (\d+) plates, (\d+) patterns; crew emblems: (\d+) plates, (\d+) patterns$"),
     "DJ 카드: 아이콘 {0}개, 플레이트 {1}개, 플레이트 패턴 {2}개; 크루 엠블럼: 플레이트 {3}개, 패턴 {4}개"),
    (re.compile(r"^DJ cards: (\d+) icons, (\d+) plates, (\d+) patterns$"),
     "DJ 카드: 아이콘 {0}개, 플레이트 {1}개, 플레이트 패턴 {2}개"),
    (re.compile(r"^jackets: not yet, songs show without them\. (.*)$"), "자켓: 아직 없음. 곡이 자켓 없이 나옵니다. {0}"),
    (re.compile(r"^DJ cards: not yet, every DJ card keeps the basic icon and plate\. (.*)$"),
     "DJ 카드: 아직 없음. DJ 카드는 기본 아이콘과 플레이트를 씁니다. {0}"),
]


def part(line):
    """A song list part's line as the server printed it, in the system's language."""
    if language() != "ko":
        return line
    for shape, korean in PARTS:
        found = shape.match(line.strip())
        if found:
            return korean.format(*found.groups())
    return line


KO = {
    # ---- the pages' names in the steps' row, their titles and their own keys
    "Welcome": "시작", "Set up an openDMT3 server": "openDMT3 서버 설정",
    "Docker": "Docker", "Docker and ports": "Docker와 포트", "r  checks again": "r  다시 확인",
    "Address": "주소", "This server's address": "이 서버의 주소", "Up/Down  choose": "위/아래  고르기",
    "Access": "접근", "Who may open the admin pages": "관리 페이지를 열 수 있는 PC",
    "Admin": "관리자", "The first admin account": "첫 관리자 계정",
    "Password": "비밀번호", "The admin's password": "관리자 비밀번호", "Up/Down  the other box": "위/아래  다른 칸",
    "Game": "곡 목록", "The song list": "곡 목록", "Tab  completes   Up/Down  one found": "Tab  자동 완성   위/아래  찾은 것",
    "Installer": "설치 파일", "The installer to hand out": "나눠 줄 설치 파일",
    "Up/Down  choose   Tab  to the path": "위/아래  고르기   Tab  경로로",
    "Confirm": "확인", "Ready to set up": "설정 준비", "1-6  change that answer": "1-6  그 답 바꾸기",
    "Setup": "설정", "Setting up": "설정하는 중",
    "Done": "완료", "Your server is running": "서버가 실행 중입니다",
    # ---- the fields' labels
    "Admin pages": "관리 페이지", "ID": "ID", "Again": "한 번 더", "Path": "경로", "File": "파일",
    # ---- Welcome
    "This sets up an openDMT3 server: the game connects to it, and its site keeps\n"
    "the logins, the records and the launcher to download.":
        "openDMT3 서버를 설정합니다. 게임이 이 서버에 접속하고, 서버의 사이트가 로그인과 기록, 내려받을 런처를 "
        "맡습니다.",
    "It will:": "할 일:",
    "  1. check Docker and the ports the server uses (%d, %d and %d)":
        "  1. Docker와 서버가 쓰는 포트(%d, %d, %d)를 확인합니다",
    "  2. ask for the server's address, who may open the admin pages, the admin's ID and password, the song list "
    "and the installer to hand out":
        "  2. 이 서버의 주소, 관리 페이지를 열 수 있는 PC, 관리자 ID와 비밀번호, 곡 목록을 가져올 곳, 나눠 줄 설치 "
        "파일을 묻습니다",
    "  3. show every answer on one page before anything is done":
        "  3. 무엇이든 하기 전에 모든 답을 한 페이지에 보여 줍니다",
    "  4. get the server's image, make the account, read the song list, start it":
        "  4. 서버 이미지를 받고, 계정을 만들고, 곡 목록을 가져온 뒤 서버를 시작합니다",
    "What you need:": "필요한 것:",
    "  - Docker, running on this PC": "  - 이 PC에서 실행 중인 Docker",
    "  - your own client data (a folder or an archive), or a song list the launcher saved":
        "  - 직접 가지고 있는 클라이언트 데이터(폴더나 압축 파일), 또는 런처가 저장한 곡 목록",
    "Every page can be changed later.": "모든 페이지는 나중에 바꿀 수 있습니다.",
    # ---- Docker and ports
    "Looking at Docker and the ports...": "Docker와 포트를 확인하는 중...",
    "      fix: ": "      해결: ",
    "The server cannot start until these are fixed.": "이 문제를 고치기 전에는 서버를 시작할 수 없습니다.",
    "Docker is ready, and the ports are free for the server.": "Docker가 준비되었고, 서버가 쓸 포트가 비어 있습니다.",
    "Docker is still being looked at.": "아직 Docker를 확인하는 중입니다.",
    "The server cannot start until the problems above are fixed.": "위 문제를 고치기 전에는 서버를 시작할 수 없습니다.",
    # ---- the address
    "this PC only": "이 PC에서만", "kept for this server": "이 서버에 저장된 주소", "the default route": "기본 경로",
    "Looking at this PC's addresses...": "이 PC의 주소를 확인하는 중...",
    "Players reach the server at this PC's address: in their browser for the site, and\n"
    "in the launcher. These are the addresses this PC has on its networks.":
        "플레이어는 이 PC의 주소로 서버에 접속합니다. 사이트는 브라우저에서, 게임은 런처에서 이 주소를 씁니다. "
        "아래는 이 PC가 네트워크에서 가진 주소입니다.",
    "The site: ": "사이트: ", "The game: %s:%d": "게임: %s:%d",
    "Only this PC reaches this address; other PCs need one of the others.":
        "이 주소로는 이 PC만 접속할 수 있습니다. 다른 PC에서는 다른 주소가 필요합니다.",
    # ---- who may open the admin pages
    "The admin pages are a site of their own, on port %d. Only this PC opens them, unless\n"
    "you let the other PCs on this network open them too (a server with no screen of its\n"
    "own is run from another PC that way).":
        "관리 페이지는 포트 %d의 별도 사이트입니다. 이 PC에서만 열 수 있고, 허락하면 같은 네트워크의 다른 "
        "PC에서도 열 수 있습니다(화면이 없는 서버는 그렇게 다른 PC에서 관리합니다).",
    "This PC only": "이 PC에서만", "This PC and the other PCs on its network": "이 PC와 같은 네트워크의 다른 PC",
    "The admin pages: %s (this PC only)": "관리 페이지: %s (이 PC에서만)",
    "The admin pages: ": "관리 페이지: ", "On this PC also ": "이 PC에서는 다음 주소도: ",
    # ---- the first admin account
    "Looking at the server's database...": "서버의 데이터베이스를 확인하는 중...",
    "Accounts in the server's database already: %d.": "서버의 데이터베이스에 이미 있는 계정: %d개.",
    "No account is made: sign in with the admin account you have.":
        "계정을 만들지 않습니다. 가지고 있는 관리자 계정으로 로그인하세요.",
    "The owner's account, with the admin pages: you sign in to the site with it, and play\n"
    "with it too. Its ID is what the game's keypad types.":
        "운영자 계정입니다. 관리 페이지를 쓸 수 있고, 이 계정으로 사이트에 로그인하고 플레이도 합니다. ID는 게임 "
        "키패드로 입력할 수 있는 글자입니다.",
    "The admin account you have stays as it is.": "가지고 있는 관리자 계정은 그대로 둡니다.",
    "Signs in as %s (IDs are kept in capitals).": "로그인 ID: %s (ID는 대문자로 저장됩니다).",
    "The database is still being looked at.": "아직 데이터베이스를 확인하는 중입니다.",
    "1 to %d characters": "1~%d자", "only letters and digits": "영문자와 숫자만",
    # ---- the password
    "Type a password twice, or leave both empty and one is made for you; it is shown once\n"
    "at the end. The game's keypad types it too: %d to %d letters or digits.":
        "비밀번호를 두 번 입력하거나, 둘 다 비워 두면 만들어 드립니다. 만든 비밀번호는 마지막에 한 번만 보여 "
        "드립니다. 게임 키패드로도 입력하므로 영문자와 숫자 %d~%d자입니다.",
    "A password is made for you and shown once at the end.": "비밀번호를 만들어 마지막에 한 번만 보여 드립니다.",
    "%d to %d characters": "%d~%d자", "typed the same twice": "두 번 똑같이 입력",
    # ---- the song list
    "Type or paste the path to your client data: its folder (or a folder above it), an\n"
    "archive holding it (.zip, .7z, .rar; a split one by its first part), or a song list\n"
    "the launcher saved. The server reads only the song list, which holds the jackets and\n"
    "the DJ cards too. Empty: none now; ./dmt3 catalog PATH imports it later.":
        "클라이언트 데이터의 경로를 입력하거나 붙여 넣으세요. 그 폴더(또는 그 위의 폴더), 클라이언트 데이터를 담은 "
        "압축 파일(.zip, .7z, .rar, 나뉜 압축 파일은 첫 부분), 또는 런처가 저장한 곡 목록입니다. 서버는 곡 목록만 "
        "읽으며, 곡 목록에는 자켓과 DJ 카드도 들어 있습니다. 비워 두면 지금은 읽지 않고, 나중에 ./dmt3 catalog "
        "PATH로 가져옵니다.",
    "Looking in the usual places...": "자주 쓰는 곳을 찾아보는 중...",
    "Found on this PC:": "이 PC에서 찾은 것:",
    "No song list now: songs show as numbers until ./dmt3 catalog PATH imports it.":
        "지금은 곡 목록이 없습니다. ./dmt3 catalog PATH로 가져오기 전까지 곡이 번호로 나옵니다.",
    "Looking at it...": "확인하는 중...",
    "the client data: ": "클라이언트 데이터: ",
    "only the files the server needs are taken out, into a folder of its own, then removed":
        "서버에 필요한 파일만 별도 폴더로 꺼내 읽은 뒤 지웁니다",
    "links inside it are followed (more folders mounted read-only: %d)":
        "안의 링크도 따라갑니다(읽기 전용으로 더 연결한 폴더: %d개)",
    "links into %s cannot be followed in the container": "컨테이너 안에서 따라갈 수 없는 링크: %s",
    "the admin pages' Song list, Import: offered": "관리 페이지의 곡 목록에서 가져오기: 쓸 수 있음",
    "the admin pages' Song list, Import: not offered (only its owner reads these files); ./dmt3 catalog imports it "
    "again":
        "관리 페이지의 곡 목록에서 가져오기: 쓸 수 없음(이 파일은 주인만 읽을 수 있습니다). 다시 가져올 때는 "
        "./dmt3 catalog",
    "It is still being looked at.": "아직 확인하는 중입니다.",
    "An archive: the server's own 7-Zip looks into it when it reads it": "압축 파일: 서버가 읽을 때 서버의 7-Zip으로 엽니다",
    # ---- the installer to hand out
    "The one ./dmt3 build left: ": "./dmt3 build가 만든 파일: ", "A file": "파일", "None for now": "지금은 없음",
    "The site's Download page hands out the launcher's installer.": "사이트의 다운로드 페이지가 런처 설치 파일을 나눠 줍니다.",
    "./dmt3 build makes one; a file you have works too.": "./dmt3 build로 만들거나, 가지고 있는 파일을 써도 됩니다.",
    "The Download page says there is no installer yet; ./dmt3 setup --installer FILE puts one.":
        "다운로드 페이지에는 아직 설치 파일이 없다고 나옵니다. ./dmt3 setup --installer FILE로 넣습니다.",
    "Type the installer's path.": "설치 파일의 경로를 입력하세요.",
    "no such file: ": "없는 파일: ",
    "version %s, %s": "버전 %s, %s", "not written in the file": "파일에 적혀 있지 않음",
    "Choose an installer that is there, or None for now.": "있는 설치 파일을 고르거나 '지금은 없음'을 고르세요.",
    # ---- the confirm page
    "accounts in the database: %d (none is made)": "데이터베이스에 있는 계정: %d개(만들지 않음)",
    "%s, password %s": "%s, 비밀번호 %s", "typed": "입력함", "made for you": "만들어 드림",
    "none now (./dmt3 catalog imports it later)": "지금은 없음(나중에 ./dmt3 catalog로 가져옴)",
    "ready": "준비됨", "this PC and the other PCs on its network": "이 PC와 같은 네트워크의 다른 PC",
    "Song list from": "곡 목록을 가져올 곳", "none for now": "지금은 없음",
    "Nothing is done until Enter. Press a number to change that answer.":
        "Enter를 누르기 전에는 아무것도 하지 않습니다. 답을 바꾸려면 그 번호를 누르세요.",
    "Import again": "다시 가져오기", "offered on the admin pages' Song list": "관리 페이지의 곡 목록에서",
    "with ./dmt3 catalog": "./dmt3 catalog로",
    "Enter starts the setup. It gets the server's image first (pulled, or built when it cannot be),\n"
    "which takes a few minutes the first time.":
        "Enter를 누르면 설정을 시작합니다. 먼저 서버 이미지를 받습니다(받을 수 없으면 만듭니다). 처음에는 몇 분 "
        "걸립니다.",
    # ---- the setup's progress
    "Server image": "서버 이미지", "Data folder": "데이터 폴더", "Admin account": "관리자 계정", "Song list": "곡 목록",
    "Jackets": "자켓", "DJ cards": "DJ 카드", "Server up": "서버 시작", "Check": "확인",
    "waiting": "기다리는 중", "running": "실행 중", "skipped": "건너뜀",
    "The setup stopped at %s.": "설정이 멈춘 단계: %s.",
    "The server is set up and running.": "서버를 설정했고 실행 중입니다.",
    "Each step in turn; the image takes a few minutes the first time.":
        "단계를 차례로 진행합니다. 이미지는 처음에 몇 분 걸립니다.",
    "Trying again.": "다시 시도합니다.", "The setup is still running.": "아직 설정하는 중입니다.",
    "built": "만듦", "pulled": "받음", "not said by the server": "서버가 말하지 않음",
    "%s, with the admin pages": "%s, 관리 페이지 사용", "made": "만듦", "on the Download page": "다운로드 페이지에 있음",
    "started": "시작함", "the database has accounts": "데이터베이스에 계정이 있음", "no song list now": "지금은 곡 목록 없음",
    "waiting for the server": "서버를 기다리는 중", "the site and the game port answer": "사이트와 게임 포트가 응답합니다",
    "failed": "실패", "the step that was running": "실행 중이던 단계",
    # ---- the last page
    "The site:": "사이트:", "  on this PC:": "  이 PC에서:", "  from other PCs:": "  다른 PC에서:",
    "not reachable at this address (./dmt3 setup again to choose another)":
        "이 주소로는 다른 PC가 접속할 수 없습니다(다른 주소를 고르려면 ./dmt3 setup을 다시 실행하세요)",
    " (on this PC also %s)": " (이 PC에서는 %s)", " (this PC only)": " (이 PC에서만)",
    "The admin pages:  ": "관리 페이지:  ",
    "Sign in with the admin account you have.": "가지고 있는 관리자 계정으로 로그인하세요.",
    "The admin account:": "관리자 계정:", "  password  ": "  비밀번호  ", "the one you typed": "입력한 비밀번호",
    "The admin account (the password is shown only this once):": "관리자 계정(비밀번호는 이번에 한 번만 보여 드립니다):",
    "(see the setup's log)": "(설정 기록을 보세요)",
    "Next:": "다음 할 일:",
    "  1. Open the admin pages, %s, and sign in.": "  1. 관리 페이지(%s)를 열고 로그인하세요.",
    "  1. Open the admin pages, %s on this PC, and sign in.": "  1. 이 PC에서 관리 페이지(%s)를 열고 로그인하세요.",
    "  2. Make the players' accounts on Players: each gives a message to send.":
        "  2. 플레이어 탭에서 플레이어 계정을 만드세요. 계정마다 보낼 메시지가 나옵니다.",
    "  3. Send each player their message: it has the site's Download page and the steps.":
        "  3. 각 플레이어에게 메시지를 보내세요. 메시지에 사이트의 다운로드 페이지와 할 일이 들어 있습니다.",
    "./dmt3 alone lists the other commands.": "./dmt3만 입력하면 다른 명령이 나옵니다.",
    # ---- the plain prompts
    "== Step %d of %d: %s": "== %d/%d단계: %s", "Setup stopped.": "설정을 멈췄습니다.",
    "Enter starts the setup, 1-%d changes an answer, b goes back": "Enter: 설정 시작, 1-%d: 답 바꾸기, b: 뒤로",
    "Enter tries again, b goes back": "Enter: 다시 시도, b: 뒤로", "Enter checks again, b goes back": "Enter: 다시 확인, b: 뒤로",
    "Enter closes this": "Enter: 닫기", "Enter goes on": "Enter: 다음", ", b goes back": ", b: 뒤로",
    "   (chosen)": "   (선택됨)",
    "%s: number, Enter keeps the chosen one, b goes back: ": "%s: 번호를 입력하세요(Enter: 그대로, b: 뒤로): ",
    "%s%s (b goes back): ": "%s%s (b: 뒤로): ",
    # ---- the drawn pages
    "Make the window at least %d x %d to see the setup.": "설정을 보려면 창을 %d x %d 이상으로 키우세요.",
    "openDMT3 server setup": "openDMT3 서버 설정", "step %2d of %2d": "%2d/%2d단계", "What this means:": "이렇게 됩니다:",
    "Enter  close": "Enter  닫기", "Enter  try again   Ctrl-C  quit": "Enter  다시 시도   Ctrl-C  끝내기",
    "Enter  check again   Ctrl-C  quit": "Enter  다시 확인   Ctrl-C  끝내기",
    "Enter  next   Ctrl-C  quit": "Enter  다음   Ctrl-C  끝내기",
    "Esc  back   ": "Esc  뒤로   ", "More than one: ": "여러 개: ",
    "The site: %s%s": "사이트: %s%s", " (from other PCs: %s)": " (다른 PC에서: %s)",
    "Admin %s, %s": "관리자 %s, %s", "with the password you typed": "입력한 비밀번호", "password %s": "비밀번호 %s",
    # ---- ./dmt3's checks (doctor), shown on the Docker page too
    "docker is not installed": "docker가 설치되어 있지 않습니다",
    "install Docker Engine (Linux) or Docker Desktop (Windows, macOS)":
        "Docker Engine(Linux)이나 Docker Desktop(Windows, macOS)을 설치하세요",
    "docker is installed": "docker가 설치되어 있습니다",
    "Docker does not answer": "Docker가 응답하지 않습니다",
    "start Docker (sudo systemctl start docker, or open Docker Desktop)":
        "Docker를 시작하세요(sudo systemctl start docker, 또는 Docker Desktop 열기)",
    "Docker answers": "Docker가 응답합니다",
    "docker compose is missing": "docker compose가 없습니다",
    "install the Docker Compose plugin (docker-compose-plugin)": "Docker Compose 플러그인(docker-compose-plugin)을 설치하세요",
    "docker compose is installed": "docker compose가 설치되어 있습니다",
    "the server image %s is here": "서버 이미지가 있습니다: %s",
    "the server image %s is not here yet": "서버 이미지가 아직 없습니다: %s",
    "./dmt3 up (it gets the image first: the published one, or --build builds this clone's)":
        "./dmt3 up (먼저 이미지를 받습니다. 공개된 이미지를 받거나 --build로 이 사본의 이미지를 만듭니다)",
    "port %d is the server's": "포트 %d: 서버가 쓰고 있습니다",
    "port %d is free": "포트 %d: 비어 있습니다",
    "port %d is taken by another program": "포트 %d: 다른 프로그램이 쓰고 있습니다",
    "stop that program, or publish another port under ports: in compose.yaml":
        "그 프로그램을 끄거나 compose.yaml의 ports:에 다른 포트를 쓰세요",
    "port %d is %s and %s at once": "포트 %d: %s, %s 모두 이 포트를 씁니다",
    # The parts a port can be two of at once (./dmt3's clashes).
    "the game's": "게임", "the site's": "사이트", "the admin pages'": "관리 페이지", "Caddy's HTTP": "Caddy의 HTTP",
    "Caddy's HTTPS": "Caddy의 HTTPS", "Caddy's own for the admin pages": "관리 페이지용 Caddy",
    "./dmt3 up gives the admin pages the next free port": "./dmt3 up이 관리 페이지에 다음 빈 포트를 줍니다",
    "./dmt3 ports --game N, --web N, --admin N, --http N or --https N gives one of them another":
        "./dmt3 ports --game N, --web N, --admin N, --http N, --https N로 그중 하나를 옮기세요",
    "no data folder yet (the volume %s): ./dmt3 setup makes it": "데이터 폴더가 아직 없습니다(볼륨 %s). ./dmt3 setup이 만듭니다",
    "the data folder is looked at once the image is built": "데이터 폴더는 이미지를 만든 뒤에 확인합니다",
    "the data folder (the volume %s) is writable by the server": "서버가 데이터 폴더(볼륨 %s)에 쓸 수 있습니다",
    "the server cannot write its data folder (the volume %s)": "서버가 데이터 폴더(볼륨 %s)에 쓸 수 없습니다",
}
