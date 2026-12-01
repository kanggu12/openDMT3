# The launcher's installer's window, and the language of the Windows a test runs on, for the Wine tests that run the
# installer: sourced by install_and_play.sh, offline_play.sh, play_a_song.sh, ingame.sh, remote_play.sh, setup_over.sh
# and repair.sh before their container starts (WINE_LANG goes into its docker run). They define windows (one line a
# visible window: its id, "|", its title, then "|" and its place, or the line's end) and C (the container) before they
# call the functions here.
#
# OPENDMT3_WINE_LANG runs a test on a Windows shown in another language: Wine takes Windows' language and its code
# page from the container's locale (ko_KR.UTF-8: a Korean Windows, code page 949). Unset, each test's own (English).
WINE_LANG=()
# Given after the script's own -e options, so it wins over the LANG a script sets for its file names. LC_ALL too: the
# images have no Korean locale, and Wine takes LC_ALL's all the same (LANG alone left it English); each shell in the
# container then warns once that it cannot use that locale itself, which changes nothing.
[ -n "${OPENDMT3_WINE_LANG:-}" ] && WINE_LANG=(-e "LANG=$OPENDMT3_WINE_LANG" -e "LC_ALL=$OPENDMT3_WINE_LANG")
# The installer's title is in the language it speaks (the one the player picked in the launcher, else Windows'):
# "openDMT3 Setup", or "openDMT3 설치" on a Korean Windows (opendmt3/client/i18n.py's setup.window). Matched as the
# whole title in windows' list, so neither the launcher's own window nor another title that starts the same is taken.
SETUP_LINE='\|openDMT3 (Setup|설치)(\||$)'

# True while the installer's window is on the screen.
setup_shown() { windows | grep -qE "$SETUP_LINE"; }

# Keys pressed in the installer's window (xdotool's names: Return, Left), one after the other. The window is found by
# its id in windows' list: xdotool's own search by title found no window titled in Korean in a container whose locale
# Xlib does not have.
setup_keys() {
  local win
  # The first of its lines in the list (a window has one).
  win=$(windows | grep -E "$SETUP_LINE" | head -1 | cut -d'|' -f1)
  # Not on the screen: no key goes anywhere else, and the caller hears so.
  [ -n "$win" ] || return 1
  # Focused first, as a person's click would; each key a moment after the one before, as a person presses them.
  docker exec -e DISPLAY=:99 "$C" sh -c "xdotool windowfocus --sync $win; xdotool key --delay 200 $*"
}

# The installer's window's size (WxH) in windows' list, or nothing when it is not on the screen or the list gives no
# places: what tells the installer still asking from its next view, in any language (its words change its size).
setup_size() { windows | grep -E "$SETUP_LINE" | head -1 | sed -nE 's/.*Geometry: ([0-9]+x[0-9]+).*/\1/p'; }
