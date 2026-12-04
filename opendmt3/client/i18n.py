"""The launcher's words, in English and Korean.

The launcher speaks the language Windows is shown in (Korean, else English; state.system_language) until the player
picks one on the guide's first page or on the LAUNCHER page. Each entry is (English, Korean). Placeholders use
str.format names. The words of errors are in errors.py, shared with the site.

The pages' names are the menu's, in English in both languages as both sites' menus and OpenDMTQ's launcher have them
(pages.TITLES): a sentence that sends the player to a page names it so ("the ONLINE page", "ONLINE 페이지").
"""

import re

from opendmt3.core import errors

TEXT = {
    # ---------------------------------------------------------------------------------------------- frame
    "app.tagline": ("Open-source TECHNIKA 3 project", "오픈소스 TECHNIKA 3 프로젝트"),
    "bottom.play": ("PLAY", "PLAY"),
    "bottom.playing": ("PLAYING", "PLAYING"),
    "bottom.report": ("Save a report", "보고서 저장"),
    "status.ready": ("Ready to play.", "플레이할 준비가 됐습니다."),
    "status.choose_folder": ("Choose the client data first, on the GAME page.",
                             "GAME 페이지에서 클라이언트 데이터를 먼저 고르세요."),
    "status.sign_in_first": ("Sign in on the ONLINE page first.", "먼저 ONLINE 페이지에서 로그인하세요."),
    # On the ONLINE page itself: what is missing, never a pointer to the page one is on.
    "status.sign_in": ("Sign in first.", "먼저 로그인하세요."),
    "status.connect_first": ("Connect to a server first.",
                             "먼저 서버에 연결하세요."),
    "status.fix_check": ("Fix the ready check first.",
                         "준비 점검의 빨간 줄을 먼저 고치세요."),
    "status.choose_folder.here": ("Choose the client data first.",
                                  "먼저 클라이언트 데이터를 고르세요."),
    # FREE PLAY, said once: the game is always free to play here.
    "game.freeplay.always": ("Always on", "늘 켬"),
    # The first-start guide as a row of GENERAL on the LAUNCHER page.
    "about.guide.row": ("First-start guide", "처음 시작 안내"),
    "status.game_open": ("The game is open. Close it first.", "게임이 열려 있습니다. 먼저 닫으세요."),
    "status.preparing": ("Getting the game ready: {step}", "게임을 준비하는 중: {step}"),
    "status.starting": ("Starting the game...", "게임을 시작하는 중..."),
    "play.getting_ready.title": ("PLAY", "PLAY"),
    "play.getting_ready": ("Getting the game ready.", "게임을 준비하는 중입니다."),
    "play.phase.song_list": ("Reading the song list...", "곡 목록을 읽는 중..."),
    "status.playing": ("The game is open. The launcher waits until it closes.",
                       "게임이 열려 있습니다. 닫힐 때까지 런처가 기다립니다."),
    # The game opened with a card the server gave since the last PLAY (a new password, or a move to a new card on
    # its site): taken by itself, said once on the same line.
    "status.playing.new_card": ("The game is open with this server's new card, ending {end}. The launcher waits "
                                "until it closes.",
                                "이 서버가 준 새 카드(끝자리 {end})로 게임을 열었습니다. 게임이 닫힐 때까지 런처가 "
                                "기다립니다."),
    "status.ended": ("The game closed after {time}.", "{time} 동안 플레이하고 게임이 닫혔습니다."),
    "status.crashed": ("The game closed by itself. The HELP page says what to try.",
                       "게임이 저절로 닫혔습니다. HELP 페이지에 해 볼 것이 있습니다."),
    "status.saved": ("Saved. It applies at the next PLAY.", "저장했습니다. 다음 PLAY부터 적용됩니다."),
    "status.saved.now": ("Saved.", "저장했습니다."),
    "status.updated": ("Updated to {v}.", "{v} 버전으로 업데이트했습니다."),
    "status.not_updated": ("The update to {v} was not installed; this is still {now}. Try again on the LAUNCHER page.",
                           "{v} 버전으로 업데이트하지 못했습니다. 지금 버전은 {now}입니다. LAUNCHER 페이지에서 다시 해 보세요."),
    "status.error": ("{error}", "{error}"),
    "status.signed_out": ("The server no longer takes your sign-in. Sign in again on the ONLINE page.",
                          "서버가 이 로그인을 더는 받지 않습니다. ONLINE 페이지에서 다시 로그인하세요."),

    # ------------------------------------------------------------------------------------------- common
    "common.on": ("On", "켬"),
    "common.off": ("Off", "끔"),
    "common.change": ("Change", "바꾸기"),
    "common.open": ("Open", "열기"),
    "common.cancel": ("Cancel", "취소"),
    "common.ok": ("OK", "확인"),
    "common.close": ("Close", "닫기"),
    "common.minutes": ("{m} min", "{m}분"),
    "common.seconds": ("{s} s", "{s}초"),

    # --------------------------------------------------------------------------------------------- play
    "play.title": ("TECHNIKA 3", "TECHNIKA 3"),
    # The line under PLAY's title: where PLAY plays, as OpenDMTQ's says the server it plays on.
    "play.on.this_pc": ("On this PC", "이 PC에서 플레이"),
    "play.on.server": ("On {name}", "{name}에서 플레이"),
    "play.on.offline": ("Offline, as a guest", "오프라인, 손님으로 플레이"),
    "play.ready": ("Ready check", "준비 점검"),
    "play.checking": ("Checking...", "점검하는 중..."),
    "play.ok": ("OK", "정상"),
    "play.will_change": ("ready at PLAY", "PLAY 때 준비됩니다"),
    "play.rest": ("The rest is made ready at PLAY.", "나머지는 PLAY 때 준비됩니다."),
    "play.go.game": ("Client data", "클라이언트 데이터"),
    "play.go.online": ("ONLINE", "ONLINE"),
    "play.last": ("Last game", "지난 플레이"),
    "play.last.none": ("No game yet.", "아직 플레이 기록이 없습니다."),
    "play.pattern": ("pattern {n}", "패턴 {n}"),
    # A play's result beside its score (pages/common.py): its max combo; the result screen's own words.
    "play.combo": ("{n} combo", "{n} 콤보"),
    "play.all_combo": ("ALL COMBO", "ALL COMBO"),
    "play.perfect_play": ("PERFECT PLAY", "PERFECT PLAY"),
    "play.last.ok": ("{time} of play, closed normally.", "{time} 플레이한 뒤 게임을 닫았습니다."),
    "play.last.crash": ("{time} of play, then the game closed by itself.", "{time} 플레이한 뒤 게임이 저절로 닫혔습니다."),

    # ----------------------------------------------------------------------------------- ready-check lines
    "check.folder": ("Client data", "클라이언트 데이터"),
    "check.client": ("PC client", "PC 클라이언트"),
    "check.files": ("The game's files", "게임 파일"),
    "check.running": ("The game is open: close it first", "게임이 열려 있습니다. 먼저 닫으세요"),
    "check.step:free play": ("FREE PLAY", "FREE PLAY"),
    "check.step:settings": ("Game settings (screen, sound)", "게임 설정(화면, 소리)"),
    "check.step:client": ("Copy of the PC client", "PC 클라이언트 사본"),
    "check.step:guest unlock": ("Hidden patterns", "숨은 패턴"),
    "check.step:server address": ("Server address", "서버 주소"),

    # ------------------------------------------------------------------------------------------- screen
    "screen.display": ("Display", "디스플레이"),
    "screen.mode": ("Mode", "화면 모드"),
    "screen.mode.fullscreen": ("Full screen", "전체 화면"),
    "screen.mode.window": ("Window", "창"),
    "screen.mode.hint.fullscreen": ("Over the whole main monitor.", "주 모니터 전체에 표시합니다."),
    "screen.mode.hint.window": ("A framed window you can move, at the size below.",
                                "옮길 수 있는 창입니다. 크기는 아래에서 고릅니다."),
    "screen.size": ("Window size", "창 크기"),
    "screen.size.hint": ("Sizes keep the game's 5:3 shape. Sizes larger than this monitor are left out.",
                         "게임 화면 비율(5:3)을 그대로 둔 크기입니다. 이 모니터보다 큰 크기는 빠집니다."),
    "screen.frames": ("Frames", "프레임"),
    "screen.picture": ("Picture", "화질"),
    "screen.vsync": ("VSync", "VSync"),
    "screen.pacing": ("Frame pacing", "프레임 간격"),
    "screen.pacing.music": ("Locked to the music", "음악에 맞춤"),
    "screen.pacing.game": ("The game's own", "게임 기본"),
    "screen.pacing.even": ("Even", "고르게"),
    "screen.pacing.hint": ("Even makes every frame the same length; Locked to the music also keeps a song's notes on "
                           "its music.",
                           "‘고르게’는 모든 프레임 간격을 같게 합니다. ‘음악에 맞춤’은 노트도 곡의 음악에 맞춥니다."),
    "screen.motion": ("Motion clarity", "잔상 줄이기"),
    "screen.motion.off": ("Off", "끔"),
    "screen.motion.crt": ("CRT beam", "CRT 빔"),
    "screen.motion.bfi": ("Black frames", "검은 프레임"),
    "screen.motion.hint": ("The CRT beam and black frames light each frame for part of its refreshes, as a CRT did: "
                           "moving notes smear less, the picture is darker, and the game runs at 60 frames a second.",
                           "CRT 빔과 검은 프레임은 CRT처럼 프레임마다 화면을 잠깐만 밝힙니다. 움직이는 노트의 잔상이 "
                           "줄고 화면은 어두워지며, 게임은 초당 60프레임으로 돕니다."),
    # What of Windows' keeps motion clarity off on this screen (window_room.refresh_advice, the in-game layer's rule).
    "screen.motion.hint.dynamic": ("Windows' dynamic refresh rate gives the game {now} Hz on this screen: for motion "
                                   "clarity, choose {hz} Hz in place of Dynamic in Windows' display settings.",
                                   "이 화면은 Windows의 동적 새로 고침 빈도 때문에 게임에 {now}Hz로 보입니다. 잔상 "
                                   "줄이기를 쓰려면 Windows 디스플레이 설정에서 동적 대신 {hz}Hz를 고르세요."),
    "screen.motion.hint.set_lower": ("This screen is set to {now} Hz: for motion clarity, set it to {hz} Hz in "
                                     "Windows' display settings.",
                                     "이 화면은 {now}Hz로 설정되어 있습니다. 잔상 줄이기를 쓰려면 Windows 디스플레이 "
                                     "설정에서 {hz}Hz로 바꾸세요."),
    # The rate the songs run at in the next game, and why (window_room.songs_rate, the in-game layer's own rule): a state
    # and, only where Windows' display settings give more, the one key that opens them.
    "screen.songs": ("Songs", "곡"),
    "screen.songs.screen": ("{hz} Hz · this screen's refresh rate", "{hz}Hz · 이 화면의 주사율"),
    "screen.songs.set_lower": ("{hz} Hz · the screen is set to {now} Hz (up to {highest} Hz)",
                               "{hz}Hz · 화면이 {now}Hz로 설정됨 (최대 {highest}Hz)"),
    "screen.songs.dynamic": ("{hz} Hz · Windows' dynamic refresh rate gives programs {now} Hz (the screen runs at "
                             "{signal} Hz)",
                             "{hz}Hz · Windows의 동적 새로 고침 빈도로 프로그램에는 {now}Hz (화면은 {signal}Hz)"),
    "screen.songs.pacing": ("60 Hz · frame pacing is the game's own", "60Hz · 프레임 간격이 게임 기본"),
    "screen.songs.motion": ("60 Hz · motion clarity is on", "60Hz · 잔상 줄이기가 켜짐"),
    "screen.songs.build": ("60 Hz · the game in the client data is another version",
                           "60Hz · 클라이언트 데이터의 게임이 다른 버전"),
    "screen.songs.settings": ("Display settings", "디스플레이 설정"),
    "screen.fps": ("FPS counter", "FPS 표시"),
    "screen.fps.hint.on": ("The frames a second and the time of a frame, small and faint in a corner of the game.",
                           "초당 프레임 수와 한 프레임의 시간을 게임 화면 구석에 작고 흐리게 표시합니다."),
    "screen.fps.position": ("Position", "위치"),
    "screen.fps.position.top_left": ("Top left", "왼쪽 위"),
    "screen.fps.position.top_right": ("Top right", "오른쪽 위"),
    "screen.fps.position.bottom_left": ("Bottom left", "왼쪽 아래"),
    "screen.fps.position.bottom_right": ("Bottom right", "오른쪽 아래"),
    # Where the in-game overlay sets the counter in that corner: under the notes, in the corner the game's FREE PLAY
    # held (the layer leaves that label out).
    "screen.fps.position.hint": ("Bottom right is under the notes, where the game's FREE PLAY was.",
                                 "오른쪽 아래는 노트 아래, 게임의 FREE PLAY가 있던 자리입니다."),
    "screen.shape": ("Picture shape", "화면 비율"),
    "screen.shape.keep": ("Keep", "비율 유지"),
    "screen.shape.fill": ("Fill", "채우기"),
    "screen.shape.hint": ("Keep leaves bars beside the game's 5:3 picture; Fill stretches it.",
                          "‘비율 유지’는 5:3 그대로 두어 남는 곳에 띠가 생깁니다. ‘채우기’는 화면에 맞게 늘립니다."),
    "screen.bars": ("Bars", "띠"),
    "screen.bars.dark": ("Dark", "어둡게"),
    "screen.bars.blur": ("Blurred picture", "흐린 화면"),
    "screen.bars.hint.blur": ("The game's own picture, enlarged, blurred and dark.",
                              "게임 화면을 키워 흐리고 어둡게 채웁니다."),
    "screen.render": ("Drawn at", "그리는 크기"),
    "screen.render.game": ("1280×768", "1280×768"),
    "screen.render.display": ("Screen size", "화면 크기"),
    "screen.render.hint.game": ("The game draws its own 1280×768 picture and the upscale filter enlarges it.",
                                "게임이 원래 크기인 1280×768로 그리고, 확대 필터로 화면에 맞춰 키웁니다."),
    "screen.render.hint.display": ("The game draws at the screen's own size; the upscale filter is not used.",
                                  "게임이 화면 크기 그대로 그립니다. 확대 필터는 쓰지 않습니다."),
    "screen.textures": ("Textures", "텍스처"),
    "screen.textures.original": ("Original", "원본"),
    "screen.textures.2x": ("Enlarged 2x", "2배 확대"),
    "screen.textures.hint.2x": ("The graphics card redraws the game's own pictures at twice their size, with finer edges.",
                                "게임 그림을 그래픽카드가 2배 크기로 다시 그려 윤곽이 또렷해집니다."),
    "screen.upscale": ("Upscale filter", "확대 필터"),
    "screen.upscale.off": ("Off", "끔"),
    "screen.upscale.smooth": ("Smooth", "부드럽게"),
    "screen.upscale.fsr1": ("AMD FSR 1", "AMD FSR 1"),
    "screen.upscale.nis": ("NVIDIA NIS", "NVIDIA NIS"),
    "screen.upscale.anime4k": ("Anime4K", "Anime4K"),
    "screen.sharpness": ("Sharpness", "선명도"),
    "screen.sharpness.hint": ("How much AMD FSR 1 and NVIDIA NIS sharpen, from 0 to 100.",
                              "AMD FSR 1과 NVIDIA NIS가 게임 화면을 얼마나 선명하게 할지 0~100으로 고릅니다."),
    "screen.antialiasing": ("Anti-aliasing", "안티에일리어싱"),
    "screen.antialiasing.off": ("Off", "끔"),
    "screen.antialiasing.fxaa": ("FXAA", "FXAA"),
    "screen.antialiasing.smaa-low": ("SMAA Low", "SMAA 낮음"),
    "screen.antialiasing.smaa-medium": ("SMAA Medium", "SMAA 보통"),
    "screen.antialiasing.smaa-high": ("SMAA High", "SMAA 높음"),
    "screen.antialiasing.smaa-ultra": ("SMAA Ultra", "SMAA 최고"),
    "screen.antialiasing.ssaa-2x": ("SSAA 2x", "SSAA 2x"),
    "screen.antialiasing.ssaa-4x": ("SSAA 4x", "SSAA 4x"),
    "screen.antialiasing.hint.ssaa": ("The game draws {n} times the screen's pixels and openDMT3 brings them down to it.",
                                      "게임이 화면 픽셀 수의 {n}배로 그리고, openDMT3가 화면 크기로 줄입니다."),
    "screen.glow": ("Glow", "글로우"),
    "screen.videos": ("Background videos", "배경 영상"),
    "screen.color": ("Color", "색감"),
    "screen.brightness": ("Brightness", "밝기"),
    "screen.brightness.hint": ("All four from -50 to 50; 0 is the game's own picture.",
                               "네 가지 모두 -50부터 50까지이고, 0이 게임 원래 화면입니다."),
    "screen.contrast": ("Contrast", "대비"),
    "screen.saturation": ("Saturation", "채도"),
    "screen.gamma": ("Gamma", "감마"),
    "screen.gamma.hint": ("The middle tones; black and white stay as they are.",
                          "중간 밝기만 바뀌고 검은색과 흰색은 그대로입니다."),
    "screen.advanced": ("Advanced", "고급"),
    "screen.preload": ("Load ahead", "미리 읽기"),
    "screen.preload.hint": ("Reads songs and videos before they are needed: shorter waits, more memory.",
                            "곡과 영상을 미리 읽습니다. 기다림이 줄고 메모리를 더 씁니다."),
    "screen.flip": ("Flip model", "플립 모델"),
    "screen.flip.hint": ("In full screen, each frame goes to Windows instead of being copied (Direct3D 9Ex).",
                        "전체 화면에서 프레임을 복사하지 않고 Windows에 바로 넘깁니다(Direct3D 9Ex)."),
    "screen.pass_times": ("Measure the picture's GPU time", "게임 화면의 GPU 시간 측정"),
    "screen.pass_times.hint": ("Times each step of the picture on the graphics card; the times go into the launcher's log and the report.",
                              "화면을 그리는 단계마다 그래픽 카드에서 걸린 시간을 재서 런처 로그와 보고서에 남깁니다."),
    # -------------------------------------------------------------------------------------------- sound
    "sound.volumes": ("Volume", "음량"),
    "sound.master": ("Master", "전체"),
    "sound.master.hint": ("All of the game's sound, the same value as the game's own menu under SOUND.",
                         "게임 소리 전체입니다. 게임 안 메뉴의 사운드와 같은 값입니다."),
    "sound.music": ("Music", "음악"),
    # Measured: the game applies its own music volume to a song's music only, and none to its key
    # sounds; the rows say what that leaves to the player.
    # One fact each: the menus' music follows Master, which a person would not guess.
    "sound.music.hint": ("A song's music; the menus' music follows Master.",
                         "곡의 음악입니다. 메뉴 음악은 전체 음량을 따릅니다."),
    # The in-game sound panel's word for the same row (its column has room for KEYS, not KEYSOUNDS): both say Keys.
    "sound.keys": ("Keys", "키음"),
    "sound.keys.hint": ("The key sounds' volume, set by openDMT3.",
                        "openDMT3가 맞추는 키음 음량입니다."),
    "sound.eq": ("Equalizer", "이퀄라이저"),
    "sound.eq_60": ("60 Hz", "60 Hz"),
    "sound.eq_250": ("250 Hz", "250 Hz"),
    "sound.eq_1k": ("1 kHz", "1 kHz"),
    "sound.eq_4k": ("4 kHz", "4 kHz"),
    "sound.eq_12k": ("12 kHz", "12 kHz"),
    "sound.eq_12k.hint": ("A sound device playing at 22,050 Hz or less has no room for it: the game's panel then shows it off.", '소리 장치가 22,050Hz 이하로 재생하면 이 대역을 담을 수 없어 게임 안 판에 꺼짐으로 보입니다.'),
    "sound.output": ("Output", "출력"),
    "sound.device": ("Device", "장치"),
    "sound.device.default": ("Windows' default output", "Windows 기본 출력"),
    "sound.device.missing": ("A device that is not connected", "연결되지 않은 장치"),
    "sound.device.gone": ("The chosen device is not connected: the game plays on Windows' default output.",
                          "고른 장치가 연결되어 있지 않아 Windows 기본 출력으로 소리를 냅니다."),
    "sound.mixer": ("Mixer", "믹서"),
    "sound.mixer.directsound": ("DirectSound", "DirectSound"),
    "sound.mixer.openal": ("OpenAL Soft", "OpenAL Soft"),
    "sound.mixer.openal-exclusive": ("Exclusive", "단독"),
    "sound.mixer.hint": ("DirectSound is Windows' own; OpenAL Soft takes a shorter way to the device; Exclusive "
                         "keeps the device for the game alone. Where OpenAL Soft cannot open the device, DirectSound "
                         "plays.",
                         "DirectSound는 Windows가 섞고, OpenAL Soft는 더 짧은 경로로 장치에 보내며, ‘단독’은 장치를 게임 혼자 씁니다. OpenAL Soft가 "
                         "장치를 열지 못하면 소리는 DirectSound로 납니다."),
    "sound.mixer.fell_back": ("In the last game, OpenAL Soft could not open the device, so DirectSound played.",
                              "지난 게임에서는 OpenAL Soft가 장치를 열지 못해 DirectSound로 소리를 냈습니다."),
    "sound.mixer.not_loaded": ("In the last game, OpenAL Soft's libraries did not load, so DirectSound played. "
                               "Repair them on the HELP page.",
                               "지난 게임에서는 OpenAL Soft 라이브러리를 불러오지 못해 DirectSound로 소리를 냈습니다. "
                               "HELP 페이지의 복구로 고치세요."),
    "sound.low_latency": ("Low latency", "저지연"),
    "sound.low_latency.hint": ("While the game runs, this device's sound goes in its driver's shortest steps: 2.7 ms with "
                               "Windows' own driver, where 10 ms is usual.",
                               "게임이 켜져 있는 동안 이 장치의 소리를 드라이버의 가장 짧은 단위로 섞습니다. Windows 기본 "
                               "드라이버에서는 보통 10 ms가 2.7 ms가 됩니다."),
    "sound.low_latency.held": ("In the last game, this device's sound went in {ms} ms steps ({usual} ms without this).",
                               "지난 게임에서는 이 장치의 소리를 {ms} ms 단위로 섞었습니다(끄면 {usual} ms)."),
    "sound.low_latency.other": ("In the last game, this device's sound went in {ms} ms steps, as another program "
                                "had asked.",
                                "지난 게임에서는 다른 프로그램이 요청한 대로 이 장치의 소리를 {ms} ms 단위로 "
                                "섞었습니다."),
    "sound.low_latency.kept": ("In the last game, this device's sound went in {ms} ms steps: its driver or Windows "
                               "allowed none shorter.",
                               "지난 게임에서는 이 장치의 소리를 {ms} ms 단위로 섞었습니다. 드라이버나 Windows가 더 짧은 "
                               "단위를 허락하지 않았습니다."),
    "sound.offset": ("Audio offset", "소리 지연 보정"),
    "sound.offset.hint": ("Holds a song's notes this many milliseconds behind its music, for a device that plays late (Bluetooth, HDMI).",
                         "곡의 노트를 음악보다 이만큼(ms) 늦춥니다. 블루투스, HDMI처럼 소리가 늦게 나는 장치에 맞춥니다."),
    # ----------------------------------------------------------------------------------------- controls
    "controls.device": ("Input", "입력"),
    "controls.input": ("You play with",
                       "조작"),
    "controls.input.mouse": ("Mouse", "마우스"),
    "controls.input.touch": ("Touch screen", "터치스크린"),
    "controls.input.hint.mouse": ("The pointer stays on screen.", "포인터가 화면에 보입니다."),
    # Every finger plays (0.3.0: openDMT3's own touch screen library in the game).
    "controls.input.hint.touch": ("The pointer is hidden. Every finger plays, as on the cabinet.",
                                  "포인터를 숨깁니다. 기체처럼 여러 손가락으로 칠 수 있습니다."),
    "game.files": ("Game files", "게임 파일"),
    "game.folder": ("Client data", "클라이언트 데이터"),
    "game.folder.none": ("No client data chosen yet", "아직 고른 클라이언트 데이터가 없습니다"),
    "game.folder.choose": ("Choose the folder or the archive your client data is in.",
                           "클라이언트 데이터가 든 폴더나 압축 파일을 고르세요."),
    "game.change": ("Change...", "바꾸기..."),
    "game.songlist.hint": ("The song list, with the jackets and the DJ cards, is the file a server's admin uploads.",
                          "곡 목록(자켓과 DJ 카드 포함)은 서버 관리자가 올리는 파일입니다."),
    "game.songlist.save": ("Save the song list...", "곡 목록 저장..."),
    "game.songlist.send": ("Send the song list to this server…",
                           "이 서버로 곡 목록 보내기…"),
    "songlist.save.title": ("Save the song list", "곡 목록 저장"),
    "songlist.save.message": ("Where should the song list go?", "곡 목록을 어디에 저장할까요?"),
    "songlist.save.detail": ("The song list, its jackets and the DJ cards from your client data, about 14 MB, for a "
                             "server's admin to upload on its Song list tab.",
                             "클라이언트 데이터의 곡 목록과 자켓, DJ 카드입니다(약 14 MB). 서버 관리자가 곡 목록 탭에서 올립니다."),
    "songlist.save.path": ("File", "파일"),
    "songlist.save.button": ("Save", "저장"),
    "songlist.save.replace.title": ("Replace the file", "파일 바꾸기"),
    "songlist.save.replace": ("{name} is there already. Replace it?", "{name} 파일이 이미 있습니다. 바꿀까요?"),
    "songlist.save.replace.detail": ("The file there goes, and the new song list takes its place.",
                                     "있던 파일은 지우고 새 곡 목록으로 바꿉니다."),
    "songlist.save.replace.button": ("Replace", "바꾸기"),
    "songlist.saving.title": ("Saving", "저장 중"),
    "songlist.saving": ("Reading the song list from the client data...", "클라이언트 데이터에서 곡 목록을 읽는 중..."),
    "songlist.saved": ("The song list is saved: {songs} songs.", "곡 목록을 저장했습니다. 곡 {songs}개입니다."),
    "songlist.saved.detail": ("{path} ({size})", "{path} ({size})"),
    "songlist.failed": ("The song list was not saved.", "곡 목록을 저장하지 못했습니다."),
    "songlist.send.title": ("Send the song list", "곡 목록 보내기"),
    "songlist.send.ask": ("Send the song list to this server?", "이 서버로 곡 목록을 보낼까요?"),
    "songlist.send.detail": ("{server}: it replaces the song list, the jackets and the DJ cards there.",
                             "{server} 서버의 곡 목록, 자켓, DJ 카드를 바꿉니다."),
    "songlist.send.button": ("Send", "보내기"),
    "songlist.sending.title": ("Sending", "보내는 중"),
    "songlist.sending": ("Sending the song list to this server...", "이 서버로 곡 목록을 보내는 중..."),
    "songlist.sent": ("The server took the song list: {songs} songs.", "서버가 곡 목록을 받았습니다. 곡 {songs}개입니다."),
    "songlist.sent.detail": ("{server}", "{server}"),
    "songlist.not_sent": ("The song list was not sent.", "곡 목록을 보내지 못했습니다."),
    "status.songlist.saved": ("Saved the song list: {path}", "곡 목록을 저장했습니다: {path}"),
    "status.songlist.sent": ("The server took the song list: {songs} songs.", "서버가 곡 목록을 받았습니다. 곡 {songs}개입니다."),
    "game.cabinet": ("Cabinet", "기체"),
    "game.freeplay": ("FREE PLAY", "FREE PLAY"),
    "game.unlock": ("Show hidden patterns", "숨은 패턴 보이기"),
    "game.unlock.hint": ("Opens to guests the patterns the cabinet kept for members.",
                         "기체가 회원에게만 보여 주던 패턴을 손님 플레이에도 엽니다."),
    "game.data": ("Operator data", "운영 데이터"),
    "game.data.hint": ("Rankings, bookkeeping and the cabinet's settings.", "랭킹, 장부, 기체 설정입니다."),

    # ------------------------------------------------------------------------------------------- online
    "online.where": ("Where you play", "플레이 방식"),
    "online.mode": ("You play",
                    "플레이"),
    "online.mode.this_pc": ("On this PC", "이 PC에서"),
    "online.mode.offline": ("Offline", "오프라인"),
    "online.mode.hint.this_pc": ("Sign-ins and records are kept on this PC.",
                                 "로그인과 기록을 이 PC에 둡니다."),
    "online.mode.hint.offline": ("No server: everyone plays with NO ID CARD, and nothing is recorded.",
                                 "서버 없이 모두 NO ID CARD로 플레이합니다. 기록은 남지 않습니다."),
    "online.mode.server": ("Another server", "다른 서버"),
    "online.mode.hint.server": ("A server someone runs: its owner gives you the address, your ID and a password. Sign-ins and records are kept there.",
                                "누군가 운영하는 서버입니다. 운영자가 주소와 ID, 비밀번호를 줍니다. 로그인과 기록은 그 서버에 남습니다."),
    "online.address": ("The site's address", "사이트 주소"),
    "online.connect": ("Connect", "연결"),
    "online.connecting": ("Connecting...", "연결하는 중..."),
    # As the command line says it (--server), and as OpenDMTQ's launcher begins it.
    "online.connected": ("Connected to {base}: openDMT3 {version}, the game at {game}.",
                         "{base}에 연결했습니다. openDMT3 {version}, 게임 주소 {game}."),
    "online.signin": ("Sign in", "로그인"),
    "online.signed": ("Signed in as {dj} ({login_id}). The game logs in with this card.", "{dj}({login_id}) 계정으로 로그인했습니다. 게임은 이 카드로 로그인합니다."),
    "online.signout": ("Sign out", "로그아웃"),
    "check.remote": ("Server sign-in", "서버 로그인"),
    "online.players": ("Players", "플레이어"),
    "online.players.none": ("No player yet. Add one: their card goes in when they play.",
                            "아직 플레이어가 없습니다. 추가하면 그 사람이 플레이할 때 카드가 꽂힙니다."),
    "online.plays": ("Plays next",
                     "다음에 플레이"),
    "online.pick": ("Choose", "고르기"),
    "online.add": ("Add a player", "플레이어 추가"),
    "online.id": ("ID", "ID"),
    # A form's fields: an example of what to type in an empty field, in the faint grey, and what each takes
    # under it, in the hint's ink (the accounts' own limits).
    "online.id.example": ("NOVA", "NOVA"),
    "online.dj.example": ("DJ NOVA", "DJ NOVA"),
    "online.address.example": ("192.168.0.10:4730", "192.168.0.10:4730"),
    "online.id.hint": ("Up to {max} letters or digits.", "영문과 숫자 {max}자까지."),
    "online.password.hint": ("{min} to {max} letters or digits.", "영문과 숫자 {min}~{max}자."),
    "online.dj.hint": ("Up to {max} characters.",
                       "{max}자까지."),
    # The sign-in (the sites' door): the server it signs in to, Remember my ID, a wrong ID or password in one sentence
    # (as the site says it), the way back when the password is gone, a banned account's plate, signed in.
    # Under the choice of another server, after the server connected to: its address opened again, to connect to
    # another one.
    "online.server.change": ("Change", "변경"),
    "online.remember": ("Remember my ID on this PC", "이 PC에 ID 저장"),
    # The server's other ways in, each key saying what it does: in this PC's browser, or on another device (a phone
    # or a PC) where a code is typed or its QR code scanned.
    "online.signin.browser": ("Sign in in the browser", "브라우저로 로그인"),
    "online.signin.code": ("Sign in on another device", "다른 기기로 로그인"),
    "online.browser.waiting": ("Sign in on the page the browser opened. The launcher waits for it.",
                               "브라우저에 열린 페이지에서 로그인하세요. 런처가 기다립니다."),
    "online.cancel": ("Cancel", "취소"),
    "online.code.title": ("Sign in on another device", "다른 기기로 로그인"),
    "online.code.detail": ("On another device, a phone or a PC, open {address}, sign in and type this code, or scan "
                           "the QR code.",
                           "다른 기기(휴대폰이나 PC)에서 이 주소를 열고 로그인한 뒤 이 코드를 입력하거나 QR 코드를 "
                           "찍으세요: {address}"),
    "online.signin.wrong": ("ID or password does not match.", "ID 또는 비밀번호가 맞지 않습니다."),
    "online.forgot": ("Forgot your password? The server's owner can give you a new one.",
                      "비밀번호를 잊었다면 서버 운영자에게 새 비밀번호를 받으세요."),
    "online.banned": ("This account is banned", "정지된 계정입니다"),
    "online.banned.reason": ("Reason", "사유"),
    "online.banned.lift": ("The server's owner can lift the ban.", "서버 운영자가 정지를 풀 수 있습니다."),
    "online.banned.other": ("Sign in with another ID", "다른 ID로 로그인"),
    "online.signing_out": ("Signing out...", "로그아웃하는 중..."),
    "online.signed.on": ('The game logs in with this card.', '게임은 이 카드로 로그인합니다.'),
    "error.signin.no_id": ("Type your ID.", "ID를 입력하세요."),
    "unpack.password.none": ("Type the archive's password.", "압축 파일의 암호를 입력하세요."),
    "error.signin.no_password": ("Type your password.", "비밀번호를 입력하세요."),
    # The connection test (client/server_test.py): the card, its steps and what each says.
    "server_test": ("Connection test", "연결 테스트"),
    "server_test.run": ("Test the connection", "연결 테스트"),
    "server_test.again": ("Test again", "다시 테스트"),
    "server_test.copy": ("Copy the result", "결과 복사"),
    "server_test.copied": ("The connection test's result is copied.", "연결 테스트 결과를 복사했습니다."),
    "server_test.running": ("Testing...", "테스트 중..."),
    "server_test.address": ("Address", "주소"),
    "server_test.site": ("Site and version", "사이트와 버전"),
    "server_test.game": ("The game's port", "게임 포트"),
    "server_test.sign_in": ("Sign-in", "로그인"),
    "server_test.address.ok": ("{base} is {ip}.", "{base}의 주소는 {ip}입니다."),
    "server_test.address.bad": ("{address} is not an address.",
                                "주소 형식이 아닙니다: {address}"),
    "server_test.address.fix": ("Type the address the server's owner gave you, such as 192.168.0.10 or "
                                "https://dmt3.example.org.",
                                "서버 운영자에게 받은 주소를 입력하세요. 예: 192.168.0.10, https://dmt3.example.org"),
    "server_test.address.unknown": ("No address found for {host}.", "{host}의 주소를 찾지 못했습니다."),
    "server_test.address.unknown.fix": ("Check the name for typos, and that this PC is on the network.",
                                        "이름에 오타가 없는지, 이 PC가 네트워크에 연결돼 있는지 확인하세요."),
    "server_test.site.ok": ("openDMT3 {version} answered in {ms} ms.",
                            "openDMT3 {version} 서버가 {ms} ms 만에 응답했습니다."),
    "server_test.site.none": ("Nothing answers at {base}.", "{base}에서 응답이 없습니다."),
    "server_test.site.none.fix": ("Check that the server is running, the port in the address (4730 unless its owner "
                                  "gave another), and that a firewall lets it through.",
                                  "서버가 켜져 있는지, 주소의 포트(운영자가 따로 알려 주지 않았다면 4730)가 맞는지, "
                                  "방화벽이 막지 않는지 확인하세요."),
    "server_test.site.other": ("{base} does not answer as an openDMT3 server does.",
                               "{base} 주소의 응답이 openDMT3 서버와 다릅니다."),
    "server_test.site.other.fix": ("Check the address: it is the site's, the one the server's owner gave you.",
                                   "주소를 확인하세요. 서버 운영자가 알려 준 사이트 주소여야 합니다."),
    # Something answers with bytes that are no HTTP: the game's port typed for the site's.
    "server_test.site.not_a_site": ("{base} answers, but not as a site does.",
                                    "{base}에서 응답이 오지만 사이트의 응답이 아닙니다."),
    "server_test.site.not_a_site.fix": ("It may be the game's port: type the site's address, the one the server's owner "
                                        "gave you (4730 unless they gave another).",
                                        "게임 포트일 수 있습니다. 서버 운영자가 알려 준 사이트 주소를 입력하세요(따로 "
                                        "알려 주지 않았다면 포트는 4730)."),
    "server_test.site.version": ("The server runs openDMT3 {server}; this launcher is {launcher}.",
                                 "서버는 openDMT3 {server}, 이 런처는 {launcher}입니다."),
    "server_test.site.version.fix.newer": ("Update this launcher on the LAUNCHER page.",
                                           "LAUNCHER 페이지에서 런처를 업데이트하세요."),
    # The command line's own fix where the window's points at one of its pages (cli.py, --test-server).
    "server_test.site.version.fix.newer.cli": ("Update this launcher: openDMT3-cmd.exe --update.",
                                               "런처를 업데이트하세요: openDMT3-cmd.exe --update."),
    "server_test.site.version.fix.older": ("Ask the server's owner to update the server.",
                                           "서버 운영자에게 서버 업데이트를 요청하세요."),
    "server_test.game.ok": ("{ip}:{port} takes the game's connection.",
                            "게임 포트 {ip}:{port}: 게임 연결을 받습니다."),
    "server_test.game.closed": ("{ip}:{port} does not take the game's connection.",
                                "게임 포트 {ip}:{port}: 게임 연결을 받지 않습니다."),
    "server_test.game.closed.fix": ("Ask the server's owner to open TCP port {port} in its firewall and router.",
                                    "서버 운영자에게 방화벽과 공유기에서 TCP {port} 포트를 열어 달라고 하세요."),
    "server_test.sign_in.none": ("Not signed in yet, so not tested.", "아직 로그인하지 않아 확인하지 않았습니다."),
    "server_test.sign_in.ok": ("Signed in as {dj} ({login_id}).", "{dj}({login_id})로 로그인돼 있습니다."),
    "server_test.sign_in.gone": ("The server no longer takes your sign-in.", "서버가 이 로그인을 더 이상 받지 않습니다."),
    "server_test.sign_in.gone.fix": ("Sign in again on the Sign in card.", "로그인 카드에서 다시 로그인하세요."),
    "server_test.sign_in.gone.fix.cli": ("Sign in again: openDMT3-cmd.exe --sign-in ID.",
                                         "다시 로그인하세요: openDMT3-cmd.exe --sign-in ID."),
    # A step that broke on something nobody foresaw: it fails there, and the log has the details.
    "server_test.broke": ("The test stopped here; the launcher's log says why.",
                          "테스트가 여기서 멈췄습니다. 이유는 런처 로그에 있습니다."),
    "server_test.passed": ("Every step passed: the game can play on this server.",
                           "모든 단계를 통과했습니다. 이 서버에서 게임을 할 수 있습니다."),
    "server_test.failed": ("Stopped at {step}.", "{step} 단계에서 멈췄습니다."),
    # Each step's name inside that sentence: in lower case in English, as words in a sentence are.
    "server_test.address.in": ("the address", "주소"),
    "server_test.site.in": ("the site and its version", "사이트와 버전"),
    "server_test.game.in": ("the game's port", "게임 포트"),
    "server_test.sign_in.in": ("the sign-in", "로그인"),
    # A password field's Show at its right end, and Hide once the words show.
    "field.show": ("Show", "보기"),
    "field.hide": ("Hide", "숨기기"),
    "online.password": ("Password", "비밀번호"),
    "online.dj": ("DJ name", "DJ 이름"),
    "online.added": ("Added {name}.", "{name} 플레이어를 추가했습니다."),
    "online.remove": ("Delete", "삭제"),
    "online.remove.title": ("Delete player", "플레이어 삭제"),
    "online.remove.ask": ("Delete {name}?", "{name} 플레이어를 삭제할까요?"),
    "online.remove.detail": ("Their cleared stages go with them, and this cannot be undone.",
                             "클리어한 스테이지 기록도 함께 지워지며 되돌릴 수 없습니다."),
    "online.guest": ("Guest (NO ID CARD)", "손님(NO ID CARD)"),
    # On the empty place of the member's card (no card goes in): the game's own words, in both languages.
    "play.no_card": ("NO ID CARD", "NO ID CARD"),
    "play.who": ("Who plays", "플레이할 사람"),
    "play.player": ("Player",
                    "플레이하는 사람"),
    "play.records": ("Open my records", "내 기록 보기"),
    "play.records.hint": ("Rankings, songs and your best scores, in the browser.",
                          "랭킹과 곡, 내 최고 점수를 브라우저로 봅니다."),
    "play.records.opening": ("Opening your records in the browser...", "브라우저에서 내 기록을 여는 중입니다..."),
    "play.records.opened": ("Your records are open in the browser.", "브라우저에서 내 기록을 열었습니다."),
    "play.who.hint": ('Their card goes in at PLAY.', 'PLAY를 누르면 이 사람의 카드가 꽂힙니다.'),
    "play.who.hint.guest": ('A guest plays with NO ID CARD and nothing is recorded.', '손님은 NO ID CARD로 플레이하고 기록은 남지 않습니다.'),
    "play.offline": ("Offline: everyone plays with NO ID CARD. The ONLINE page changes it.",
                     "오프라인: 모두 NO ID CARD로 플레이합니다. ONLINE 페이지에서 바꿀 수 있습니다."),
    "play.who.signin": ("Nobody is signed in to the server yet. Sign in on the ONLINE page.",
                        "아직 서버에 로그인하지 않았습니다. ONLINE 페이지에서 로그인하세요."),
    "play.who.connect": ("No server chosen yet. Connect to one on the ONLINE page.",
                         "아직 서버를 고르지 않았습니다. ONLINE 페이지에서 서버에 연결하세요."),
    "online.connect.go": ("Connect",
                          "연결"),
    "check.step:game library": ("In-game overlay and card reader", "게임 안 오버레이와 카드 리더"),
    "check.server": ("Server",
                     "서버"),
    "check.server.none": ("No server chosen",
                          "서버를 아직 고르지 않았습니다"),
    "check.server.down": ("Cannot reach {base}.",
                          "서버에 연결할 수 없습니다: {base}"),
    "check.database": ("Players' database",
                       "플레이어 데이터베이스"),
    "status.server": ("Starting the server on this PC...", "이 PC의 서버를 켜는 중..."),
    "status.server_failed": ("The server on this PC did not start: {error}", "이 PC의 서버가 켜지지 않았습니다: {error}"),
    "guide.login.name": ("LOG IN", "LOG IN"),
    "guide.login.title": ("Who plays?", "누가 플레이하나요?"),
    "guide.login.need": ("Add a player, or choose Offline, to go on.", "플레이어를 추가하거나 오프라인을 고르면 다음으로 넘어갑니다."),
    "guide.login.need.server": ("Connect and sign in, or choose Offline, to go on.",
                                "연결해서 로그인하거나 오프라인을 고르면 다음으로 넘어갑니다."),

    # --------------------------------------------------------------------------------------------- help
    # This PC's server's admin pages, opened signed in from the Players card (app.open_admin).
    "online.admin": ("Admin pages", "관리 페이지"),
    "online.admin.opening": ("Opening this PC's admin pages in the browser...",
                             "브라우저에서 이 PC의 관리 페이지를 여는 중입니다..."),
    "online.admin.opened": ("This PC's admin pages are open in the browser.",
                            "브라우저에서 이 PC의 관리 페이지를 열었습니다."),
    # The first player made on this PC, made the server's admin the first time its admin pages open: said once.
    "online.admin.made": ("{login_id} is now this server's admin.", "이제 {login_id} 계정이 이 서버의 관리자입니다."),
    "online.home": ('Network', '네트워크'),
    "online.home.open": ("Open this PC's server", "이 PC 서버 열기"),
    "online.home.hint.on": ("In their launcher: Another server, one of these addresses, then a player made here. The "
                            "server runs while this launcher is open.",
                            "그 PC의 런처에서 '다른 서버'를 고르고 아래 주소 중 하나를 입력한 뒤 여기서 만든 플레이어로 로그인하세요. 서버는 이 런처가 열려 있는 동안 켜져 "
                            "있습니다."),
    "online.home.starting": ("Starting the server...", "서버를 켜는 중입니다..."),
    "online.home.none": ("This PC has no network address. Is it connected?", "이 PC에 네트워크 주소가 없습니다. 네트워크 연결을 확인하세요."),
    "online.home.firewall": ("If Windows asks whether openDMT3 may use the network, allow it on private networks.",
                             "Windows가 openDMT3의 네트워크 사용을 물으면 '개인 네트워크'에서 허용하세요."),
    "online.home.opening": ("Opening this PC's server to the other PCs...", "이 PC 서버를 다른 PC에 여는 중입니다..."),
    "online.home.closing": ("Closing this PC's server to the other PCs...", "다른 PC에 열었던 서버를 닫는 중입니다..."),
    "online.home.open.done": ("This PC's server is open to the other PCs on this network.",
                              "이 PC 서버를 같은 네트워크의 다른 PC에 열었습니다."),
    "online.home.open.no_address": ("This PC's server is open, but this PC has no network address.",
                                    "이 PC 서버를 열었지만 이 PC에 네트워크 주소가 없습니다."),
    "online.home.closed": ("This PC's server is for this PC only again.", "이 PC 서버를 다시 이 PC 전용으로 돌렸습니다."),
    "about.quick": ('Quick play', '바로 플레이'),
    "about.shortcut": ("Desktop shortcut", "바탕 화면 바로 가기"),
    "about.shortcut.make": ("Make it", "만들기"),
    "about.shortcut.hint": ("TECHNIKA 3 on the desktop starts the game at once, with the player and settings chosen here.",
                            "바탕 화면의 TECHNIKA 3 바로 가기가 여기서 고른 플레이어와 설정으로 게임을 바로 시작합니다."),
    "about.shortcut.done": ("Made on the desktop: {name}", "바탕 화면에 만들었습니다: {name}"),
    "about.autostart": ("Play when Windows starts",
                        "Windows를 켜면 바로 플레이"),
    "about.autostart.on": ("The game now starts with Windows.", "이제 Windows가 시작할 때 게임이 시작합니다."),
    "about.autostart.off": ("The game no longer starts with Windows.", "이제 Windows가 시작할 때 게임을 시작하지 않습니다."),
    "records.loading": ("Reading the records...", "기록을 불러오는 중입니다..."),
    "records.connect_first": ("Connect to a server first, on the ONLINE page.",
                              "먼저 ONLINE 페이지에서 서버에 연결하세요."),
    "records.site": ("Open on the site", "사이트에서 보기"),
    "records.again": ("Try again", "다시 시도"),
    "records.plays": ("Stages cleared", "클리어한 스테이지"),
    "records.songs": ("Songs", "곡"),
    "records.charts": ("Charts", "차트"),
    "records.sessions": ("Sessions", "세션"),
    "records.time": ("Time played", "플레이 시간"),
    "records.weeks": ('Last 12 weeks', '최근 12주'),
    # A week is chosen by a click, a tap or the arrow keys (records.py): the words name no mouse.
    "records.most": ("Most in a week: {n}.", "한 주 최대 {n}."),
    "records.week": ("{start} to {end}: {n}", "{start}~{end}: {n}"),
    "records.recent": ("Recent plays", "최근 플레이"),
    "records.bests": ("Best scores", "최고 점수"),
    "records.none": ("No cleared stage yet.", "아직 클리어한 스테이지가 없습니다."),
    "records.chart": ("{mode} · Pattern {n}", "{mode} · 패턴 {n}"),
    "records.chart.level": ("{mode} · Pattern {n} · Lv {level}", "{mode} · 패턴 {n} · Lv {level}"),
    "common.hours": ("{h} h {m} min", "{h}시간 {m}분"),
    "help.checks": ("Checks", "점검"),
    "help.recheck": ("Check again", "다시 점검"),
    "help.crash": ('Game closes', '게임이 닫히면'),
    # Each with the setting it names one press away right after it (on SCREEN), named as SCREEN names it.
    "help.crash.1": ("Play in a window once. If that works, update the graphics driver.",
                     "창 모드로 한 번 플레이해 보세요. 창에서 잘 되면 그래픽 드라이버를 업데이트하세요."),
    "help.crash.1.go": ("Window mode",
                        "창 모드"),
    "help.crash.2": ("If it closes when a song starts, turn Background videos off.",
                     "곡이 시작될 때 닫히면 배경 영상을 끄세요."),
    "help.crash.2.go": ("Background videos",
                        "배경 영상"),
    "help.crash.3": ("Save a report and attach it to an issue on GitHub.", "보고서를 저장해 GitHub 이슈에 붙여 주세요."),
    "help.tools": ("Tools", "도구"),
    # The card of what puts back and takes away, from the least to the most, as OpenDMTQ's "Reset and remove".
    "help.remove": ("Put back and uninstall", "되돌리기와 제거"),
    "help.restore": ("Game files", "게임 파일"),
    "help.restore.hint": ("Every file an older openDMT3 changed in the client data goes back to how it was, and the "
                          "files it added go.",
                          "예전 openDMT3가 클라이언트 데이터에서 바꾼 파일을 모두 원래대로 되돌리고 더한 파일은 지웁니다."),
    "help.restore.title": ("Put files back", "파일 되돌리기"),
    "help.restore.ask": ("Put every changed file back?", "바꾼 파일을 모두 되돌릴까요?"),
    "help.restore.detail": ("The client data goes back to how it was before openDMT3.",
                            "클라이언트 데이터는 openDMT3 전과 같아집니다."),
    "help.restore.confirm": ("Put back", "되돌리기"),
    "help.restore.done": ("Files put back: {n}.", "파일 {n}개를 되돌렸습니다."),
    "help.restore.nothing": ("Nothing to put back.", "되돌릴 것이 없습니다."),
    "help.restore.busy": ("The game is open or PLAY is still getting it ready. Try again once it has closed.",
                          "게임이 열려 있거나 PLAY가 아직 준비 중입니다. 게임이 닫힌 뒤 다시 시도하세요."),
    "help.report": ("Report", "보고서"),
    "help.report.save": ("Save", "저장"),
    "help.report.hint": ("A zip with the launcher's log and the game's settings, for an issue. Your Windows user name, server sign-in and card number are taken out.",
                         "런처 로그와 게임 설정을 담은 zip입니다. 이슈에 붙이면 됩니다. Windows 사용자 이름, 서버 로그인, 카드 번호는 빼고 저장합니다."),
    "help.report.done": ("Saved {path}", "{path}에 저장했습니다."),
    "help.logs": ("The launcher's log", "런처 로그"),
    "help.repair": ("Repair", "복구"),
    "help.repair.row": ("Program files", "프로그램 파일"),
    "help.repair.hint": ("Compares the program's files with the installed package and puts back what is missing or "
                         "changed. The settings, players, records and the client data are not touched.",
                         "프로그램 파일을 설치된 패키지와 대조해 없거나 바뀐 파일을 되돌립니다. 설정, 플레이어, 기록, "
                         "클라이언트 데이터는 건드리지 않습니다."),
    "help.repair.working": ("Checking the program's files...", "프로그램 파일을 확인하는 중..."),
    "help.repair.working.detail": ("What is missing or changed comes back from the installed package.",
                                   "없거나 바뀐 파일은 설치된 패키지에서 되돌립니다."),
    "help.repair.fine": ("Nothing to repair.", "복구할 것이 없습니다."),
    "help.repair.fine.detail": ("All {n} files of the program are as installed.",
                                "프로그램 파일 {n}개가 모두 설치된 그대로입니다."),
    "help.repair.done": ("Repaired.", "복구했습니다."),
    "help.repair.done.detail": ("{n} of the program's files put back.",
                                "프로그램 파일 {n}개를 되돌렸습니다."),
    "help.repair.done.restart": ("{n} of the program's files put back, the launcher's own among them: it starts "
                                 "again to use them.",
                                 "프로그램 파일 {n}개를 되돌렸고, 그중에 런처 자신의 파일이 있어 런처를 다시 시작해 씁니다."),
    "help.repair.restart.key": ("Restart the launcher",
                                "런처 다시 시작"),
    "help.repair.partly": ("Not everything could be repaired.", "일부를 복구하지 못했습니다."),
    "help.repair.partly.detail": ("{n} put back, {failed} could not be. Run the openDMT3 installer again and choose "
                                  "Repair.",
                                  "파일 {n}개를 되돌렸고 {failed}개는 되돌리지 못했습니다. openDMT3 설치 프로그램을 다시 실행해 복구를 고르세요."),
    "help.repair.failed": ("Repair failed.", "복구하지 못했습니다."),
    "help.repair.source": ("This launcher was not installed by the openDMT3 installer.",
                           "이 런처는 openDMT3 설치 프로그램으로 설치하지 않았습니다."),
    "help.repair.source.detail": ("Repair works in the launcher the installer puts in.",
                                  "복구는 설치 프로그램으로 설치한 런처에서 됩니다."),
    "help.uninstall": ("Uninstall", "제거"),
    "help.uninstall.row": ("openDMT3", "openDMT3"),
    "help.uninstall.hint": ("Removes openDMT3 from this PC. You choose then whether the settings, players and "
                            "records stay.",
                            "이 PC에서 openDMT3를 제거합니다. 설정, 플레이어, 기록을 남길지는 그때 고릅니다."),
    "help.uninstall.ask": ("Uninstall openDMT3 from this PC?", "이 PC에서 openDMT3를 제거할까요?"),
    "help.uninstall.game": ("The files an older openDMT3 changed in the client data go back to how they were.",
                            "예전 openDMT3가 클라이언트 데이터에서 바꾼 파일을 원래대로 되돌립니다."),
    "help.uninstall.closes": ("The launcher closes and the program is gone a few seconds later.",
                              "런처가 닫히고 몇 초 뒤 프로그램이 지워집니다."),
    "help.uninstall.choices": ("Remove keeps the settings, players and records for a later install; Remove all "
                               "deletes them too ({size}).",
                               "제거는 설정, 플레이어, 기록을 다음 설치에 쓰도록 남기고, 모두 제거는 이것들도 지웁니다({size})."),
    "help.uninstall.keep": ("Remove",
                            "제거"),
    "help.uninstall.all": ("Remove all",
                           "모두 제거"),
    "help.uninstall.working": ("Putting the game's files back...", "게임 파일을 되돌리는 중..."),
    "help.uninstall.working.plain": ("Uninstalling openDMT3...", "openDMT3를 제거하는 중..."),
    "help.uninstall.working.detail": ("Then the launcher closes and the program is gone a few seconds later.",
                                      "끝나면 런처가 닫히고 몇 초 뒤 프로그램이 지워집니다."),
    "help.uninstall.done": ("Uninstalling openDMT3.", "openDMT3를 제거합니다."),
    "help.uninstall.done.game": ("The game's files are back as they were.", "게임 파일을 원래대로 되돌렸습니다."),
    "help.uninstall.done.all": ("The settings, players and records go too.", "설정, 플레이어, 기록도 지웁니다."),
    "help.uninstall.busy": ("Close the game first.", "먼저 게임을 닫으세요."),
    "help.uninstall.busy.detail": ("Uninstalling closes the launcher.", "제거하면 런처가 닫힙니다."),
    "help.uninstall.busy.play": ("PLAY is getting the game ready.",
                                 "PLAY가 게임을 준비하는 중입니다."),
    "help.uninstall.busy.play.detail": ("Try again once it is done.",
                                        "끝난 뒤 다시 해 보세요."),
    "help.uninstall.not_installed": ("Uninstalling works in the launcher installed by the openDMT3 installer.",
                                     "제거는 openDMT3 설치 프로그램으로 설치한 런처에서 됩니다."),
    "help.uninstall.not_installed.detail": ("This launcher runs from a folder without being installed. Delete the "
                                            "folder to remove it.",
                                            "이 런처는 설치하지 않고 폴더에서 실행 중입니다. 지우려면 그 폴더를 지우세요."),
    "help.uninstall.failed": ("Uninstall failed.", "제거하지 못했습니다."),
    "help.uninstall.failed.detail": ("{error}\nopenDMT3 is still on this PC.", "{error}\nopenDMT3는 이 PC에 남아 있습니다."),
    "help.uninstall.start_failed.detail": ("The uninstaller did not start: {error}\nWindows' Settings, Apps removes "
                                           "openDMT3 too.",
                                           "제거 프로그램이 시작되지 않았습니다: {error}\nWindows 설정의 앱에서도 openDMT3를 제거할 수 있습니다."),

    # -------------------------------------------------------------------------------------------- about
    "about.general": ("General", "일반"),
    "about.language": ("Language", "언어"),
    "about.language.system": ("Same as Windows", "Windows 언어 따르기"),
    "about.updates": ("Updates", "업데이트"),
    "about.version": ("Version {v}", "버전 {v}"),
    "about.check": ("Check for updates", "업데이트 확인"),
    "about.update_now": ("Update to {v}", "{v} 버전으로 업데이트"),
    "about.available": ("openDMT3 {v} is available.", "openDMT3 {v} 버전이 나왔습니다."),
    "about.checking": ("Checking...", "확인하는 중..."),
    "about.uptodate": ("This is the newest version.", "최신 버전입니다."),
    "about.not_installed": ("Updates work in the launcher installed by the openDMT3 installer.",
                            "업데이트는 openDMT3 설치 프로그램으로 설치한 런처에서 됩니다."),
    "about.no_source": ("No update address is set for this build.", "이 빌드에는 업데이트 주소가 없습니다."),
    "about.update_failed": ("Could not check for updates: {error}", "업데이트를 확인하지 못했습니다: {error}"),
    "about.updating.title": ("Update", "업데이트"),
    "about.updating.message": ("Updating openDMT3 to {v}...", "openDMT3를 {v} 버전으로 업데이트하는 중..."),
    "about.updating.detail": ("The launcher closes and starts again in a few seconds.", "런처가 닫혔다가 몇 초 뒤 다시 열립니다."),
    # Said in the open dialog when the delta packages did not give the signed package (client/updating.py).
    "about.updating.whole": ("The whole update is downloading instead of only what changed. Keep the launcher open.",
                             "바뀐 부분 대신 업데이트 전체를 내려받고 있습니다. 런처를 열어 두세요."),
    "about.update_failed.title": ("Update failed", "업데이트 실패"),
    "about.update_busy": ("Close the game first: the launcher closes to update.",
                          "먼저 게임을 닫으세요. 업데이트하려면 런처가 닫힙니다."),
    "about.guide": ("First-start guide", "처음 안내"),
    "about.guide.run": ("Show it again", "다시 보기"),
    "db.broken.hint": ("Its daily backups are beside it, in the backups folder; the troubleshooting guide says how "
                       "to put one back.",
                       "매일 만든 백업이 그 옆 backups 폴더에 있습니다. 백업을 되돌리는 방법은 문제 해결 안내에 있습니다."),
    "db.broken.open": ("Open the folder", "폴더 열기"),
    "quick.failed.title": ("Play", "플레이"),
    "quick.failed": ("The game cannot start yet.", "아직 게임을 시작할 수 없습니다."),
    "quick.failed.detail": ("Open the launcher to fix it.", "런처를 열어 확인하세요."),
    "quick.failed.open": ("Open the launcher", "런처 열기"),
    "start.title": ("Cannot start", "시작할 수 없음"),
    "start.newer": ("These settings are from a newer openDMT3.", "더 새로운 openDMT3에서 저장한 설정입니다."),
    "start.newer.detail": ("Install the newer launcher again to go on.\n{path}", "계속하려면 새 버전 런처를 다시 설치하세요.\n{path}"),
    "start.broken": ("The launcher's settings cannot be read.", "런처 설정을 읽을 수 없습니다."),
    "start.broken.detail": ("Start over keeps the file under another name and opens the first-start guide.\n{path}",
                            "'처음부터'를 누르면 이 파일을 다른 이름으로 남겨 두고 처음 안내를 엽니다.\n{path}"),
    "start.over": ("Start over", "처음부터"),
    "setup.window": ("openDMT3 Setup", "openDMT3 설치"),
    "setup.tab": ("Setup", "설치"),
    # The tab names the step where "Setup" would only say the window's header again.
    "setup.tab.install": ("Install", "설치"),
    "setup.tab.installed": ("Installed", "설치됨"),
    "setup.tab.failed": ("Not installed", "설치 안 됨"),
    "setup.tab.update": ("Update", "업데이트"),
    "setup.tab.done": ("Done", "완료"),
    "setup.tab.game": ("Game open",
                       "게임 실행 중"),
    "setup.tab.older": ("Older version",
                        "이전 버전"),
    "setup.install.ask": ("Install openDMT3 {v}?", "openDMT3 {v} 버전을 설치할까요?"),
    "setup.install.detail": ("It goes into your user folder with a desktop shortcut and needs no administrator rights.",
                             "사용자 폴더에 설치되고 바탕 화면에 바로 가기가 생깁니다. 관리자 권한은 필요 없습니다."),
    "setup.install": ("Install", "설치"),
    "setup.update.ask": ("Update openDMT3 to {v}?", "openDMT3를 {v} 버전으로 업데이트할까요?"),
    "setup.update.detail": ("{have} is installed now. Your settings and records stay.",
                            "지금 설치된 버전은 {have}입니다. 설정과 기록은 그대로 남습니다."),
    "setup.update": ("Update", "업데이트"),
    "setup.back.ask": ("A newer openDMT3 is installed.", "더 새로운 openDMT3가 설치돼 있습니다."),
    "setup.back.detail": ("{have} is installed; this installer has {here} and would go back to it.",
                          "지금 설치된 버전은 {have}이고, 이 설치 파일의 버전은 {here}입니다."),
    "setup.back": ("Install {here}", "{here} 버전 설치"),
    "setup.closing": ("The launcher is open: it closes first.", "열려 있는 런처는 먼저 닫힙니다."),
    "setup.for": ("It is set up for {name}.", "이 설치 파일은 {name}용입니다."),
    "setup.repair.closing": ("The launcher is open: repairing closes it first.", "열려 있는 런처는 복구 전에 닫힙니다."),
    "setup.installed": ("openDMT3 {v} is installed.", "openDMT3 {v} 버전이 설치돼 있습니다."),
    # The installer's Uninstall, with the launcher's HELP choices (help.uninstall.*).
    "setup.uninstall": ("Uninstall", "제거"),
    "setup.uninstall.detail": ("The files openDMT3 changed in the client data go back to how they were, and the "
                               "program, its shortcuts and its entry in Windows' Apps go.",
                               "openDMT3가 클라이언트 데이터에서 바꾼 파일은 원래대로 돌아가고, 프로그램과 바로 가기, "
                               "Windows 앱 목록의 항목이 사라집니다."),
    "setup.work.uninstall": ("Uninstalling", "제거 중"),
    "setup.uninstalled": ("openDMT3 is uninstalled.", "openDMT3를 제거했습니다."),
    "setup.uninstalled.kept": ("The settings, players and records stay for a later install.",
                               "설정, 플레이어, 기록은 다음 설치를 위해 남겨 두었습니다."),
    "setup.uninstalled.all": ("The settings, players and records are deleted too.", "설정, 플레이어, 기록도 지웠습니다."),
    "setup.uninstall.failed": ("openDMT3 could not be uninstalled.", "openDMT3를 제거하지 못했습니다."),
    "setup.repair": ("Repair", "복구"),
    "setup.open": ("Open openDMT3", "openDMT3 열기"),
    "setup.cancel": ("Cancel", "취소"),
    "setup.close": ("Close", "닫기"),
    "setup.again": ("Try again", "다시 시도"),
    "setup.game": ("The game is open.", "게임이 열려 있습니다."),
    "setup.game.detail": ("Finish it and close the game, then try again.", "게임을 마치고 닫은 뒤 다시 시도하세요."),
    "setup.work.install": ("Installing", "설치 중"),
    "setup.work.install.line": ("Installing openDMT3 {v}...", "openDMT3 {v} 버전을 설치하는 중..."),
    "setup.work.update": ("Updating", "업데이트 중"),
    "setup.work.update.line": ("Updating openDMT3 to {v}...", "openDMT3를 {v} 버전으로 업데이트하는 중..."),
    "setup.work.repair": ("Repairing", "복구 중"),
    "setup.work.repair.line": ("Repairing openDMT3 {v}...", "openDMT3 {v} 버전을 복구하는 중..."),
    "setup.work.back": ("Installing", "설치 중"),
    "setup.work.back.line": ("Going back to openDMT3 {v}...", "openDMT3 {v} 버전으로 되돌리는 중..."),
    "setup.starting": ("Starting the launcher...", "런처를 여는 중..."),
    "setup.done": ("openDMT3 {v} is installed.", "openDMT3 {v} 버전을 설치했습니다."),
    "setup.failed": ("openDMT3 could not be installed.", "openDMT3를 설치하지 못했습니다."),
    "setup.cause.space": ("There is not enough room on the disk.",
                          "디스크에 공간이 부족합니다."),
    "setup.cause.denied": ("Windows did not let the setup write a file.",
                           "Windows가 설치 프로그램의 파일 쓰기를 막았습니다."),
    "setup.cause.missing": ("A file the setup needs is missing.",
                            "설치에 필요한 파일이 없습니다."),
    "setup.failed.log": ("{why}\nThe log is {path}", "{why}\n로그 파일: {path}"),
    "setup.open_log": ("Open the log", "로그 열기"),
    "setup.not_started": ("openDMT3 did not start.", "openDMT3가 열리지 않았습니다."),
    "setup.not_started.detail": ("openDMT3 is installed, but it did not start: {error}", "openDMT3는 설치됐지만 열리지 않았습니다: {error}"),
    "setup.no_setup": ("This installer is incomplete. Download it again.",
                       "이 설치 파일이 온전하지 않습니다. 다시 내려받으세요."),
    "setup.too_long": ("The setup did not finish in {m} minutes.", "설치가 {m}분 안에 끝나지 않았습니다."),
    "setup.code": ("The setup ended with code {code}.", "설치 프로그램 종료 코드: {code}"),
    "setup.wrong_version": ("The setup finished, but the installed version is {found} (this installer has {here}).",
                            "설치는 끝났지만 설치된 버전이 {found}입니다(이 설치 파일은 {here})."),
    "crash.title": ("Stopped",
                    "멈춤"),
    "crash.message": ("openDMT3 stopped because of an error.", "오류로 openDMT3가 멈췄습니다."),
    "crash.detail": ("{error}\n\nWhat happened is in the log: {path}", "{error}\n\n자세한 내용은 로그에 있습니다: {path}"),
    "crash.logs": ("Open the log folder", "로그 폴더 열기"),
    "crash.action.title": ("Error", "오류"),
    "crash.action.message": ("That did not work.",
                             "그 작업을 하지 못했습니다."),
    "crash.action.named": ("{action} did not work.",
                           "‘{action}’ 작업을 하지 못했습니다."),
    "crash.action.detail": ("The details are in the launcher's log.",
                            "자세한 내용은 런처 로그에 있습니다."),
    "about.legal": ("About", "정보"),
    # The licence alone: the notice under it says what the software holds and how to use it.
    "about.license": ("openDMT3 is MIT licensed.", "openDMT3는 MIT 라이선스입니다."),
    # Two notice lines (the site's footer has the same two). The second is kept word for word, and its
    # "game data" / "게임 데이터" is the one place those words stand: what openDMT3 does not contain.
    "about.notice": ("An unofficial, non-commercial project, not affiliated with or endorsed by NEOWIZ. DJMAX and "
                     "TECHNIKA belong to NEOWIZ.\nopenDMT3 contains no game data. If the copyright holder requests it, "
                     "this project may be made private or shut down.",
                     "NEOWIZ와 관계없고 승인받지 않은 비공식 비상업 프로젝트입니다. DJMAX와 TECHNIKA의 권리는 NEOWIZ에 "
                     "있습니다.\nopenDMT3에는 게임 데이터가 포함되어 있지 않습니다. 저작권자의 요청이 있는 경우 본 "
                     "프로젝트는 비공개되거나 폐쇄될 수 있습니다."),

    # -------------------------------------------------------------------------------------------- guide
    "guide.skip": ("Skip: I set it up myself", "건너뛰기(직접 설정)"),
    "guide.back": ("Back", "뒤로"),
    "guide.next": ("Next", "다음"),
    "guide.1.name": ("POWER ON", "POWER ON"),
    "guide.1.title": ("Welcome to openDMT3", "openDMT3에 오신 것을 환영합니다"),
    # The same sentences as the LAUNCHER page's notice has (no advice to the player).
    "guide.1.notice": ("openDMT3 contains no game data. If the copyright holder requests it, this project may be made "
                       "private or shut down.",
                       "openDMT3에는 게임 데이터가 포함되어 있지 않습니다. 저작권자의 요청이 있는 경우 본 프로젝트는 "
                       "비공개되거나 폐쇄될 수 있습니다."),
    "guide.1.need": ("What you need", "준비물"),
    # The PC client is named in full once, here, where a player first reads of it.
    "guide.1.need.1": ("Your own TECHNIKA 3 client data: the game's PC client and its files, in a folder or in an archive (.zip, .7z, .rar; split, with every part in one folder).", '직접 가진 TECHNIKA 3 클라이언트 데이터가 필요합니다. 게임의 PC 클라이언트와 게임 파일입니다. 폴더도 되고 압축 파일(.zip, .7z, .rar, 분할 압축은 모든 조각을 한 폴더에)도 됩니다.'),
    "guide.1.need.2": ("Windows 10 or 11, and a mouse or a touch screen.", "Windows 10이나 11, 마우스나 터치스크린이 필요합니다."),
    "guide.2.name": ("DISC CHECK", "DISC CHECK"),
    "guide.2.title": ("Where is the game?", "게임은 어디 있나요?"),
    "guide.2.searching": ("Looking in Desktop, Downloads, Documents and the top of each drive...",
                          "바탕 화면, 다운로드, 문서, 드라이브 맨 위에서 찾는 중..."),
    # The cards under it say which form each is in (a folder, an archive): the line says what to look for.
    "guide.2.found": ("Found on this PC", "이 PC에서 찾은 것"),
    "guide.2.stop": ("Stop looking", "그만 찾기"),
    # Nothing found: the state where a card has its path (an amber lamp before it), the places looked in where a card
    # says what it holds; on the Game page's list, the line alone.
    "guide.2.none": ("Not found in the usual places on this PC", "이 PC의 흔히 두는 곳에서 찾지 못했습니다"),
    "guide.2.looked": ("Looked in {places}", "찾아본 곳: {places}"),
    "guide.2.place.desktop": ("Desktop", "바탕 화면"),
    "guide.2.place.downloads": ("Downloads", "다운로드"),
    "guide.2.place.documents": ("Documents", "문서"),
    # The two ways to choose it by hand under the empty slot, side by side: what each takes, then its key.
    "guide.2.folder": ("Folder", "폴더"),
    "guide.2.folder.takes": ("Client data in a folder, or a copy of a cabinet's drives",
                             "폴더 안의 클라이언트 데이터나 기체 드라이브 사본"),
    "guide.2.archive": ("Archive", "압축 파일"),
    "guide.2.archive.takes": (".zip · .7z · .rar, split archives too", ".zip · .7z · .rar, 나뉜 압축도"),
    "guide.2.choose": ("Choose a folder...", "폴더 고르기..."),
    # ------------------------------------------------------------------- what a path is (client/intake.py)
    # A card's state, on its chip: in the game's capitals in English (the card writes them so).
    "intake.state.ready": ("Ready", "쓸 수 있음"),
    "intake.state.unpack": ("Unpack", "풀면 쓸 수 있음"),
    "intake.state.not_here": ("Does not work here", "여기서는 못 씁니다"),
    "intake.state.not_yet": ("Not yet", "아직 없음"),
    "intake.state.checking": ("Checking", "확인 중"),
    # The same states at the end of a sentence (--inspect, --find): "Client data in a folder, 177 songs: ready".
    "intake.said.ready": ("ready", "쓸 수 있음"),
    "intake.said.unpack": ("unpack to play", "풀면 쓸 수 있음"),
    "intake.said.not_here": ("does not work here", "여기서는 못 씁니다"),
    "intake.said.not_yet": ("not yet", "아직 없음"),
    "intake.said.checking": ("checking", "확인 중"),
    # What a path is, first in its sentence.
    "intake.kind.folder": ("Client data in a folder", "폴더 안의 클라이언트 데이터"),
    "intake.kind.archive": ("Client data in an archive", "압축 파일 안의 클라이언트 데이터"),
    # What a card is, small beside its chip: the client data, in one of its two forms.
    "intake.label.folder": ("Client data in a folder", "폴더 안의 클라이언트 데이터"),
    "intake.label.archive": ("Client data in an archive", "압축 파일 안의 클라이언트 데이터"),
    # A card of no form yet: nothing chosen, nothing of the game's, or still being looked at.
    "intake.label.none": ("Client data", "클라이언트 데이터"),
    # What it holds, short, side by side on the card.
    "intake.client.original": ("original PC client", "PC 클라이언트 원본"),
    "intake.client.fixed": ("PC client", "PC 클라이언트"),
    "intake.client.modified": ("modified PC client", "수정된 PC 클라이언트"),
    "intake.client.cabinet": ("the cabinet's client", "기체용 클라이언트"),
    "intake.songs": ("{n} songs", "곡 {n}개"),
    "intake.songs.one": ("1 song", "곡 1개"),
    "intake.jackets": ("{n} jackets", "자켓 {n}개"),
    "intake.jackets.one": ("1 jacket", "자켓 1개"),
    "intake.changed": ("{n} files changed by openDMT3", "openDMT3가 바꾼 파일 {n}개"),
    "intake.changed.one": ("1 file changed by openDMT3", "openDMT3가 바꾼 파일 1개"),
    "intake.parts": ("{n} parts", "조각 {n}개"),
    "intake.space": ("{needed} needed, {free} free", "필요한 공간 {needed}, 남은 공간 {free}"),
    "intake.reading": ("reading the song list...", "곡 목록 읽는 중..."),
    "intake.in_use": ("In use", "쓰는 중"),
    # The one problem with the one thing to do, or a note: one line under the card.
    "intake.line.nested": ("It holds another archive. Both are opened.", "안에 다른 압축 파일이 있습니다. 함께 엽니다."),
    "intake.line.own": ("This is openDMT3's own download, not client data.",
                        "openDMT3 자체 파일이며 클라이언트 데이터가 아닙니다."),
    "intake.line.modified": ("Played without the screen fit.", "화면 맞춤 없이 씁니다."),
    "intake.line.older_changes": ("An older openDMT3 changed files here. Put back makes them original again.",
                                  "예전 openDMT3가 바꾼 파일이 있습니다. 되돌리면 원본으로 돌아갑니다."),
    "intake.line.cabinet_data": ("The cabinet's operator data comes along.", "기체의 운영 데이터도 함께 가져옵니다."),
    "intake.line.no_videos": ("The videos are missing: songs play without them.", "영상 파일이 없습니다. 곡은 영상 없이 진행됩니다."),
    "intake.line.no_previews": ("The previews are missing: the song select shows none.",
                                "미리보기 파일이 없습니다. 곡 선택에서 미리보기가 나오지 않습니다."),
    "intake.line.songs_no_charts": ("{n} songs have no charts and cannot be chosen.", "곡 {n}개는 차트가 없어 고를 수 없습니다."),
    "intake.line.songs_no_charts.one": ("1 song has no charts and cannot be chosen.", "곡 1개는 차트가 없어 고를 수 없습니다."),
    "intake.line.first_song_no_charts": ("The first song the game shows has no charts: the game stops when it starts. "
                                         "Copy the client data again, or unpack the archive again.",
                                         "게임이 처음 보여 주는 곡에 차트가 없어, 그 곡이 시작되면 게임이 멈춥니다. 클라이언트 데이터를 "
                                         "다시 복사하거나 압축 파일을 다시 푸세요."),
    "intake.line.no_charts": ("The file with the charts is missing: the game stops when a song starts. Copy the client "
                              "data again, or unpack the archive again.",
                              "차트가 든 파일이 없어 곡을 시작하면 게임이 멈춥니다. 클라이언트 데이터를 다시 복사하거나 압축 "
                              "파일을 다시 푸세요."),
    "intake.line.no_tutorial": ("The file with the tutorial is missing: the game stops at the tutorial. Copy the client "
                                "data again, or unpack the archive again.",
                                "튜토리얼이 든 파일이 없어 게임이 튜토리얼에서 멈춥니다. 클라이언트 데이터를 다시 복사하거나 압축 "
                                "파일을 다시 푸세요."),
    "intake.line.onedrive": ("This client data is only in OneDrive's cloud. Set its folder to \"Always keep on this "
                             "device\".",
                             "이 클라이언트 데이터는 OneDrive에만 있습니다. 그 폴더를 '이 장치에 항상 유지'로 바꾸세요."),
    "intake.line.gone": ("This is not there any more.", "이 경로는 이제 없습니다."),
    "intake.line.unreadable": ("The launcher cannot read this. Copy it to a folder of your own, such as Downloads.",
                               "런처가 읽을 수 없는 곳입니다. 다운로드 같은 내 폴더로 복사하세요."),
    "intake.line.no_space": ("Not enough free space: {needed} needed, {free} free. Choose another folder to unpack into.",
                             "공간이 부족합니다. 필요한 공간 {needed}, 남은 공간 {free}. 풀 곳으로 다른 폴더를 고르세요."),
    "intake.line.no_7zip": ("This launcher has no 7-Zip to open archives with. Repair it on the HELP page.",
                            "이 런처에 압축 파일을 열 7-Zip이 없습니다. HELP 페이지의 복구로 고치세요."),
    # What a card offers.
    "intake.unpack": ("Unpack...", "풀기..."),
    "intake.put_back": ("Put back...", "되돌리기..."),
    "intake.choose_archive": ("Choose an archive...", "압축 파일 고르기..."),
    # ---------------------------------------------------------------------- unpacking (client/unpacking.py)
    "unpack.title": ("Unpack", "풀기"),
    "unpack.tab.done": ("Done",
                        "완료"),
    "unpack.tab.failed": ("Not unpacked",
                          "풀지 못함"),
    "unpack.ask": ("Unpack the client data from this archive?", "이 압축 파일에서 클라이언트 데이터를 풀까요?"),
    "unpack.ask.nested": ("Unpack the client data from the archive inside this one?",
                          "이 압축 파일 안의 압축 파일에서 클라이언트 데이터를 풀까요?"),
    "unpack.where": ("Into {path}", "풀 곳: {path}"),
    "unpack.space": ("{needed} needed, {free} free.", "필요한 공간 {needed}, 남은 공간 {free}."),
    "unpack.other": ("Another folder...", "다른 폴더..."),
    "unpack.go": ("Unpack", "풀기"),
    "unpack.working": ("Unpacking the client data...", "클라이언트 데이터를 푸는 중..."),
    "unpack.starting": ("Reading the archive...", "압축 파일을 읽는 중..."),
    "unpack.progress": ("{done} of {total}, {left} left", "{total} 중 {done}, 남은 시간 {left}"),
    "unpack.progress.early": ("{done} of {total}", "{total} 중 {done}"),
    "unpack.stop": ("Stop", "멈추기"),
    "unpack.stop.ask": ("Stop unpacking?", "풀기를 멈출까요?"),
    "unpack.stop.detail": ("What was unpacked so far is removed.", "지금까지 푼 것은 지웁니다."),
    "unpack.stop.keep": ("Keep unpacking", "계속 풀기"),
    "unpack.stopped": ("Unpacking stopped. What was unpacked is removed.", "풀기를 멈췄습니다. 풀던 것은 지웠습니다."),
    "unpack.done": ("The client data is ready.", "클라이언트 데이터가 준비됐습니다."),
    "unpack.failed": ("The client data was not unpacked.", "클라이언트 데이터를 풀지 못했습니다."),
    "unpack.full": ("The disk filled up while unpacking. Choose a folder on a drive with more free space.",
                    "푸는 동안 디스크가 가득 찼습니다. 남은 공간이 더 많은 드라이브의 폴더를 고르세요."),
    "unpack.not_writable": ("A folder cannot be made there. Choose another folder.",
                            "그곳에는 폴더를 만들 수 없습니다. 다른 폴더를 고르세요."),
    "unpack.password.title": ("Password", "암호"),
    "unpack.password.field": ("Password", "암호"),
    "unpack.password.go": ("Open", "열기"),
    "unpack.checking": ("Checking the password...", "암호를 확인하는 중..."),
    "guide.3.name": ("SOUND CHECK", "SOUND CHECK"),
    "guide.3.title": ("How it looks and sounds.",
                      "화면과 소리를 맞춥니다."),
    "guide.4.name": ("STAGE START", "STAGE START"),
    "guide.4.title": ("Ready for stage 1", "1스테이지 준비 끝"),
    "guide.4.text": ("Press PLAY. Your client data is not changed.",
                     "PLAY를 누르면 게임이 시작됩니다. 클라이언트 데이터는 바꾸지 않습니다."),
    "guide.4.launcher": ("Open the launcher", "런처 열기"),
}


# A no-break space: a line is never broken at it (Tk breaks lines only at plain spaces).
NBSP = "\u00a0"
# Korean breaks a line at any space, and a line broken inside a phrase reads as machine-set: "설치 / 프로그램",
# "준비하는 / 중입니다", "할 수 / 없습니다", "(약 / 14 MB)". The spaces inside these stay.
KO_NOUNS = ("클라이언트 데이터", "곡 목록", "압축 파일", "게임 파일", "설치 프로그램", "설치 파일", "서버 운영자",
            "게임 포트", "DJ 카드", "DJ 이름", "관리 페이지", "배경 영상", "준비 점검", "창 모드", "화면 모드",
            "데이터베이스 파일", "키음 음량", "입력 장치", "출력 장치", "그래픽 드라이버", "문제 해결", "로그 파일",
            "새 버전", "TCP 포트", "동적 새로 고침 빈도", "새로 고침 빈도", "디스플레이 설정", "프레임 간격", "전체 화면",
            "창 크기", "사운드 장치", "연결 테스트", "관리자 페이지", "문제 해결 안내", "처음 시작 안내")
KO_KEEP = (
    # "할 수 있다/없다", "할 수도 있다": one phrase.
    (re.compile(r"(?<=\S) (수도?) (?=있|없)"), NBSP + r"\1" + NBSP),
    # "하는 중", "실행 중입니다": the word before "중" stays with it.
    (re.compile(r"(?<=\S) (?=중(?:입니다|이|에|인|입|$|[\s.,)]))"), NBSP),
    # A number and its unit, and "약" or "최대" before a number ("약 14 MB", "최대 144Hz").
    (re.compile(r"(?<=\d) (?=(?:MB|GB|KB|ms|Hz|kHz|fps|px|%)(?![A-Za-z]))"), NBSP),
    (re.compile(r"(?:(?<=^)|(?<=[\s(]))(약|최대) (?=\d)"), r"\1" + NBSP),
    # A word that points at the next one: "이 PC", "다른 서버", "이 설치 파일", "한 번".
    (re.compile(r"(?:(?<=^)|(?<=[\s(]))(이|그|저|다른|새|모든|각|한|두|세) (?=\S)"), r"\1" + NBSP),
)


def keep_phrases(text):
    """Korean `text` with no-break spaces inside the phrases a line must not be broken in (KO_NOUNS, KO_KEEP); any
    other text as it is."""
    if not text or not any("\uac00" <= ch <= "\ud7a3" for ch in text):
        return text
    for noun in KO_NOUNS:
        if noun in text:
            text = text.replace(noun, noun.replace(" ", NBSP))
    for pattern, kept in KO_KEEP:
        text = pattern.sub(kept, text)
    return text


def plain(text):
    """`text` with its no-break spaces as plain ones (what TEXT holds)."""
    return text.replace(NBSP, " ") if text else text


class Said(str):
    """Words that Words looked up, which keep their own entry's English words: two entries can share their words in
    one language (업데이트 is both the Updates and the installer's Update; 설치 both Setup and Install), so a name read
    back to English (english_of) comes from its own entry, not from the first entry with the same words."""

    # The entry's English words, formatted as the words were (None for words that did not come from Words).
    english = None


class Words:
    """Looks words up in the chosen language; a missing Korean entry falls back to English. Korean comes with its
    phrases kept on one line (keep_phrases)."""

    def __init__(self, language="en"):
        self.language = language

    def __call__(self, key, **kw):
        if kw.get("n") == 1 and key + ".one" in TEXT:
            # One of a thing has words of its own ("1 song", not "1 songs").
            key += ".one"
        en, ko = TEXT.get(key, (key, key))
        text = ko if self.language == "ko" and ko else en
        text = text.format(**kw) if kw else text
        said = Said(keep_phrases(text) if self.language == "ko" else text)
        # The same entry's English, formatted alike, for a name shown in English capitals in both languages: the words
        # alone may be another entry's too.
        said.english = en.format(**kw) if kw and en else en
        return said

    def error(self, error):
        """What a raised error says, in this language: the launcher's own words when its key is one of the launcher's
        (an unpacking's), else errors.py's (others read as their own sentence)."""
        key = getattr(error, "key", None)
        if key in TEXT:
            return self(key, **getattr(error, "params", {}))
        text = errors.say(error, self.language)
        return keep_phrases(text) if self.language == "ko" else text


_ENGLISH = {}


def english_of(text):
    """The English words of `text`'s entry (its own when Words gave it, else the first entry whose words in either
    language are `text`), or the text as it is: a card's and a dialog's name are English capitals in both languages,
    what they hold in the page's own, as the menu's and the game's own labels are."""
    english = getattr(text, "english", None)
    if english:
        # Words from Words: their own entry's English, whichever other entry has the same words.
        return english
    # Words from elsewhere: the English of the first entry with these words.
    if not _ENGLISH:
        for en, ko in TEXT.values():
            if en:
                _ENGLISH.setdefault(ko, en)
                _ENGLISH.setdefault(en, en)
    return _ENGLISH.get(plain(text), text)


def every_language(text):
    """A text in every language the launcher speaks: the words of each entry whose English or Korean words are `text` (a
    setting's name, shown in one language while the page keeps room for both, as OpenDMTQ's pages do), or the text alone
    when none is."""
    found = {text}
    for en, ko in TEXT.values():
        if plain(text) in (en, ko):
            # A Korean entry left empty falls back to the English words (Words): only the words a page can show, as
            # Words shows them.
            found.update(keep_phrases(words) for words in (en, ko) if words)
    return sorted(found)
