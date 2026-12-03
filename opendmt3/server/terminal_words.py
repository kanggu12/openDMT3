"""The server's words at a terminal, in Korean (core/language.py says when): every line opendmt3-server's commands
say to the person who runs them (setup's questions for the owner's account and what it says then, run's, start's,
stop's and status' lines with the reasons a start did not start, the banner's names, the song list read, the firewall,
expose, repair and remove), each Korean by its English as the code writes it (a format: its %s and %d in the same
order), in the site's own terms (web/strings.py). The server's log stays English, as the scripts and the people who
read it with others read it. tests/server/test_standalone.py checks that each English the code asks for has its Korean
here, and that no line of those commands is said without asking.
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
    # ---- stop, restart and logs (named under the banner; an uninstall stops the server first).
    "The server is not running.": "서버가 실행 중이 아닙니다.",
    "The server stopped.": "서버를 껐습니다.",
    "The server did not stop within %d seconds; its process was ended.":
        "서버가 %d초 안에 꺼지지 않아 프로세스를 끝냈습니다.",
    "The server was not running; starting it.": "서버가 실행 중이 아니어서 시작합니다.",
    "port %d is taken by another program: stop it first (Caddy, when it still has its settings from before expose "
    "--off), then %s restart":
        "포트 %d: 다른 프로그램이 쓰고 있습니다. 그 프로그램(expose --off 전의 설정이 남은 Caddy일 수 있습니다)을 먼저 "
        "끄고 %s restart를 실행하세요",
    "The server stopped instead of starting again; %s logs shows why.":
        "서버가 다시 시작하지 못하고 꺼졌습니다. 이유: %s logs",
    "The server runs again (process %s).": "서버가 다시 실행 중입니다(프로세스 %s).",
    "The server did not answer again within %d seconds; %s logs shows why.":
        "서버가 %d초 안에 다시 응답하지 않았습니다. 이유: %s logs",
    "No log yet (%s).": "아직 로그가 없습니다(%s).",
    # ---- setup's other settings, and what each one did.
    "each part needs a port of its own: %s": "서버의 부분마다 포트가 따로 있어야 합니다: %s",
    "ports: the game %d, the site %d": "포트: 게임 %d, 사이트 %d",
    "the admin pages: off": "관리 페이지: 꺼짐",
    "the admin pages: port %d, %s": "관리 페이지: 포트 %d, %s",
    "other PCs on the network too": "네트워크의 다른 PC에서도",
    "this PC only": "이 PC에서만",
    "Caddy's settings, for the new ports: %s (Caddy reads them when it starts)":
        "새 포트에 맞춘 Caddy 설정: %s (Caddy가 시작할 때 읽습니다)",
    "the players' address: %s": "플레이어가 여는 주소: %s",
    "no installer at %s": "설치 파일이 없습니다: %s",
    "the Download page hands out %s": "다운로드 페이지에서 나눠 주는 파일: %s",
    # ---- the song list (the first of the steps after an install), as the server's own command line says it.
    "The site shows the new song list now; the game takes it at its next login.":
        "이제 사이트에 새 곡 목록이 나옵니다. 게임에는 다음 로그인 때 들어갑니다.",
    "song list: not read. %s": "곡 목록을 읽지 못했습니다. %s",
    "song list: not read (%s); details in %s": "곡 목록을 읽지 못했습니다(%s). 자세한 내용: %s",
    "details in %s": "자세한 내용: %s",
    "song list: not saved. %s": "곡 목록을 저장하지 못했습니다. %s",
    "saved %s (%d KB)": "저장했습니다: %s (%d KB)",
    # ---- accounts and backups (the server's own command line: add-player, backup, restore).
    "refused: %s": "할 수 없습니다. %s",
    "backed up as %s": "백업했습니다: %s",
    "restored %s; the database as it was is backed up as %s": "되살렸습니다: %s (그 전 데이터베이스의 백업: %s)",
    "removed the server's data in %s; its last backup is %s": "%s의 서버 데이터를 지웠습니다. 마지막 백업: %s",
    # ---- invite: the address players open.
    "Players open %s": "플레이어가 여는 주소: %s",
    "(that is this PC's own address: %s setup --address gives the one other PCs reach)":
        "(이 PC 자신의 주소입니다. 다른 PC가 여는 주소는 %s setup --address로 정하세요)",
    # ---- firewall (the second of the steps after an install).
    "Windows' firewall still opens TCP %s: %s firewall --remove does it later.":
        "Windows 방화벽에서 TCP %s 포트가 아직 열려 있습니다. 나중에 닫기: %s firewall --remove",
    "Windows' firewall does not open TCP %s: %s firewall does it later.":
        "Windows 방화벽에서 TCP %s 포트를 열지 않았습니다. 나중에 열기: %s firewall",
    "ufw (Ubuntu, Debian):": "ufw(Ubuntu, Debian):",
    "firewalld (Fedora, RHEL):": "firewalld(Fedora, RHEL):",
    "macOS asks by itself the first time the server listens: choose Allow.":
        "macOS는 서버가 처음 연결을 받을 때 직접 묻습니다. 허용을 고르세요.",
    "the firewall was not changed: Windows' question was answered no":
        "방화벽을 바꾸지 않았습니다. Windows의 확인 창에서 아니요를 골랐습니다",
    "Windows' firewall no longer opens TCP %s.": "Windows 방화벽에서 TCP %s 포트를 닫았습니다.",
    "Windows' firewall opens TCP %s.": "Windows 방화벽에서 TCP %s 포트를 열었습니다.",
    # ---- expose: the site behind Caddy over HTTPS, and back.
    "The players' address is %s again.": "플레이어가 여는 주소를 되돌렸습니다: %s",
    "The site is on its own port again for other PCs: stop Caddy (it has port %d), then restart the server (%s "
    "restart).":
        "다른 PC는 다시 사이트의 포트로 바로 엽니다. Caddy를 끄고(포트 %d 사용 중) 서버를 다시 시작하세요(%s restart).",
    "The site is on its own port again for other PCs (restart the server: %s restart).":
        "다른 PC는 다시 사이트의 포트로 바로 엽니다(서버 다시 시작: %s restart).",
    "expose needs the site's name: %s expose dmt3.example.org":
        "expose에는 사이트 이름이 필요합니다: %s expose dmt3.example.org",
    "The site's certificate: %s, valid until %s. Caddy serves it as it is: expose again with the new files when it is "
    "renewed.":
        "사이트 인증서: %s, %s까지 유효합니다. Caddy가 그대로 씁니다. 인증서를 새로 받으면 새 파일로 expose를 다시 "
        "실행하세요.",
    "the admin pages are off: %s setup --admin-port %d turns them on":
        "관리 페이지가 꺼져 있습니다. 켜기: %s setup --admin-port %d",
    "The players' address: https://%s/": "플레이어가 여는 주소: https://%s/",
    "Caddy's settings: %s": "Caddy 설정: %s",
    "Restart the server (%s stop, then %s start): the site then answers through Caddy only.":
        "서버를 다시 시작하세요(%s stop 다음 %s start). 그 뒤로 사이트는 Caddy를 거쳐서만 응답합니다.",
    "Run Caddy (https://caddyserver.com/download) beside it: caddy run --config \"%s\" (caddy reload, with the same "
    "--config, while it runs)":
        "서버 옆에서 Caddy(https://caddyserver.com/download)를 실행하세요: caddy run --config \"%s\" (실행 중이면 같은 "
        "--config로 caddy reload)",
    ", so it lets go of port %d": ", 그래야 Caddy가 포트 %d에서 물러납니다",
    "Next:": "다음 할 일:",
    " and TCP %d (the admin pages, HTTPS)": ", TCP %d(관리 페이지, HTTPS)",
    "  3. On the router, forward TCP 80 and 443 (Caddy)%s and %d (the game) to this PC; %s firewall opens them here.":
        "  3. 공유기에서 TCP 80과 443(Caddy)%s, %d(게임) 포트를 이 PC로 포워딩하세요. 이 PC에서는 %s firewall로 "
        "엽니다.",
    # ---- repair: each check's line, its state first.
    "missing libraries: %s (fix: install them as docs/server.md says, With Python)":
        "없는 라이브러리: %s (고치기: docs/server.md의 With Python대로 설치하세요)",
    "ok    the server's libraries are there": "정상  서버의 라이브러리가 모두 있습니다",
    "damaged or missing in %s: %s": "%s에서 망가졌거나 없는 파일: %s",
    " and %d more": " 외 %d개",
    "        fix: stop the server, unpack the %s of this version again over this folder (the data folder stays as it "
    "is)":
        "        고치기: 서버를 끄고 이 버전의 %s 파일을 이 폴더 위에 다시 푸세요(데이터 폴더는 그대로 남습니다)",
    "ok    the package's files are as they were made": "정상  패키지 파일이 만들어진 그대로입니다",
    "ok    the data folder %s can be written": "정상  데이터 폴더 %s에 쓸 수 있습니다",
    "the data folder %s cannot be written (%s)": "데이터 폴더 %s에 쓸 수 없습니다(%s)",
    "ok    port %d is free or the server's": "정상  포트 %d: 비어 있거나 서버가 쓰는 중입니다",
    "port %d is taken by another program (fix: stop it, or %s setup --game-port/--web-port/--admin-port)":
        "포트 %d: 다른 프로그램이 쓰고 있습니다(고치기: 그 프로그램을 끄거나 %s setup "
        "--game-port/--web-port/--admin-port)",
    # ---- remove (an uninstall's last step): the server stopped, its data deleted or kept.
    "Delete the server's data in %s (accounts, plays, backups)? A backup is kept beside it first. [y/N] ":
        "%s의 서버 데이터(계정, 플레이 기록, 백업)를 지울까요? 지우기 전에 옆에 백업을 남깁니다. [y/N] ",
    "Nothing was removed.": "아무것도 지우지 않았습니다.",
    "the last backup, kept: %s": "남겨 둔 마지막 백업: %s",
    "The server's data is deleted.": "서버 데이터를 지웠습니다.",
    "The server's data in %s is deleted; its last backup is %s": "%s의 서버 데이터를 지웠습니다. 마지막 백업: %s",
    "Its firewall rules stay: %s firewall --remove takes them out.":
        "방화벽 규칙이 남아 있습니다. 지우기: %s firewall --remove",
    "Its firewall rules stay (TCP %s): %s firewall --remove takes them out.":
        "방화벽 규칙이 남아 있습니다(TCP %s). 지우기: %s firewall --remove",
    "this copy": "이 사본",
    "The server is stopped%s. To remove it, delete %s.": "서버를 껐습니다%s. 지우려면 %s 폴더를 지우세요.",
    " and its data kept in %s": "(데이터는 %s에 남아 있습니다)",
    # ---- a data folder the server may not write: said before anything is made in it, with the one next step.
    "the data folder %s": "데이터 폴더 %s",
    "%s in the data folder %s": "%s(데이터 폴더 %s 안)",
    "%s cannot be written (%s): the server runs as the user %s in its container; on the host, give it the folder "
    "mounted at %s: chown -R %s FOLDER":
        "%s에 쓸 수 없습니다(%s). 서버는 컨테이너 안에서 사용자 %s로 실행됩니다. 호스트에서 %s에 마운트한 폴더를 그 "
        "사용자에게 주세요: chown -R %s FOLDER",
    "this user": "이 사용자",
    "%s cannot be written (%s): give it to %s, the user this server runs as, or start the server with --data naming "
    "a folder that user may write":
        "%s에 쓸 수 없습니다(%s). 이 서버를 실행하는 사용자 %s에게 그 폴더를 주거나, 그 사용자가 쓸 수 있는 폴더를 "
        "--data로 지정해 서버를 시작하세요",
    # ---- the database: --database-state, and --copy-database's try of the copy (the Server tab's words beside them).
    "serves from: %s": "지금 쓰는 데이터베이스: %s",
    "nothing yet": "아직 없음",
    "next start:  %s %s": "다음 시작:  %s %s",
    "switches:    %s": "전환:  %s",
    "yes, copying the data first": "예, 데이터를 먼저 복사합니다",
    "no": "아니요",
    "replace allowed for: %s": "덮어써도 되는 대상: %s",
    # ---- the move into a database server (--switch-only), and the first account made only once.
    "the data is in %s already: nothing to move": "데이터가 이미 %s에 있습니다. 옮길 것이 없습니다",
    "no data here yet: nothing to move into %s": "아직 데이터가 없습니다. %s에 옮길 것이 없습니다",
    "refused: the settings name no database server to move the data into (--database URL or OPENDMT3_DATABASE)":
        "할 수 없습니다. 데이터를 옮길 데이터베이스 서버가 설정에 없습니다(--database URL 또는 OPENDMT3_DATABASE)",
    "refused: the database server at %s did not answer within %d s: check that it runs and that this server reaches "
    "its address":
        "할 수 없습니다. %s의 데이터베이스 서버가 %d초 안에 응답하지 않았습니다. 그 서버가 실행 중인지, 이 서버에서 그 "
        "주소에 닿는지 확인하세요",
    "refused: a server still serves from %s: stop it, then move the data":
        "할 수 없습니다. 서버가 아직 %s(으)로 돌고 있습니다. 그 서버를 멈춘 뒤 데이터를 옮기세요",
    "refused: not moved to %s: %s": "할 수 없습니다. %s에 옮기지 못했습니다: %s",
    "%d accounts already; none made": "계정이 이미 %d개 있어 만들지 않았습니다",
    # ---- the cache's checks (--cache-check): the sheet's words beside them.
    "Checking the cache at %s": "캐시 확인: %s",
    "The cache passed every check.": "캐시가 모든 확인을 통과했습니다.",
    "refused: no cache is set (OPENDMT3_CACHE, or the admin's Server tab names one)":
        "할 수 없습니다. 설정된 캐시가 없습니다(OPENDMT3_CACHE나 관리 페이지의 서버 탭에서 정합니다)",
    "there is no database in %s to copy": "%s에 복사할 데이터베이스가 없습니다",
    "  %-24s %10s rows there": "  %-24s %10s행 있음",
    "the switch may replace what %s holds": "전환할 때 %s에 있는 데이터를 덮어쓸 수 있습니다",
    # ---- the trusted authorities: --trust, --trust-add and --trust-remove.
    "refused: %s cannot be read (%s)": "할 수 없습니다. %s 파일을 읽을 수 없습니다(%s)",
    "added here": "여기서 추가함",
    "expired": "만료됨",
    "not_yet": "아직 유효하지 않음",
    "%d days left": "%d일 남음",
    "own (%s): %s  %s": "연결 자체의 인증 기관(%s): %s  %s",
    # ---- sign-in: the providers and the players' ways in (opendmt3-server sign-in), in the Sign-in tab's terms.
    "standard input holds no %s": "표준 입력에 %s가 없습니다",
    "certificate": "인증서",
    "private key": "개인 키",
    "%s is not FIELD=VALUE": "%s: FIELD=VALUE 꼴이 아닙니다",
    "%s cannot be read (%s)": "%s 파일을 읽을 수 없습니다(%s)",
    "password: ": "비밀번호: ",
    "ready": "준비됨",
    "needs %s": "필요한 것: %s",
    "problem: %s": "문제: %s",
    "%-16s %-5s %-20s %-30s %d linked": "%-16s %-5s %-20s %-30s 연결 %d명",
    "no sign-in providers": "로그인 공급자가 없습니다",
    "set": "설정됨",
    "not set": "설정 안 됨",
    "added %s": "추가했습니다: %s",
    "kept %s": "저장했습니다: %s",
    "the order: %s": "순서: %s",
    "removed %s": "뺐습니다: %s",
    "%s answered in %d ms: %s": "%s: %d ms 만에 응답: %s",
    "%s: %s, groups %s, %s%s, would be %s (%s)%s": "%s: %s, 그룹 %s개, %s%s, 들어올 계정 %s (%s)%s",
    "allowed": "허용됨",
    "outside": "허용 범위 밖",
    ", admin": ", 관리자",
    ", linked to %s": ", %s에 연결됨",
    "nobody": "찾은 사람이 없습니다",
    "# %s (or %s_FILE): set in this data folder's secrets.json":
        "# %s (또는 %s_FILE): 이 데이터 폴더의 secrets.json에 있음",
    "# %s_FILE (or %s): the client certificate in this data folder's settings.json (%s)":
        "# %s_FILE (또는 %s): 이 데이터 폴더의 settings.json에 있는 클라이언트 인증서 (%s)",
    "works once, until %s": "%s까지 한 번 쓸 수 있습니다",
    "any": "모든 공급자",
    "new": "새 계정",
    "used": "사용함",
    "open": "열림",
    "none": "없음",
    "revoked %s": "초대를 취소했습니다: %s",
    "no player %s on this server": "이 서버에 없는 플레이어입니다: %s",
    "%s is not waiting to be let in": "%s: 들여보내기를 기다리는 계정이 아닙니다",
    "there is no provider %s": "그런 공급자가 없습니다: %s",
    "%s: password %s, home provider %s": "%s: 비밀번호 %s, 기본 공급자 %s",
}


def tr(english):
    """`english` in the language the system is shown in, read at each call (core/language.py): its Korean here when
    Korean, else the English as it is."""
    from opendmt3.core import language
    return language.Words(KO)(english)
