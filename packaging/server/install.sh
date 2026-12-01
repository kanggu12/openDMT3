#!/bin/sh
# The openDMT3 server @VERSION@ on Linux or macOS with one command, without Docker or Python:
#
#   curl -fsSL https://github.com/kanggu12/openDMT3/releases/download/v@VERSION@/opendmt3-server-@VERSION@-linux-installer.sh | sh
#   (on macOS the same file is opendmt3-server-@VERSION@-macos-installer.sh; the same script, for the system it runs on)
#
# It takes this release's server package for this machine (opendmt3-server-@VERSION@-<system>-<processor>.tar.gz:
# linux or macos, x64 or arm64), checked against the release's SHA-256 sums (opendmt3-@VERSION@-sha256sums.txt), into
# ~/.local/share/opendmt3-server (OPENDMT3_SERVER_DIR says where), and puts the command opendmt3-server in
# ~/.local/bin (OPENDMT3_SERVER_BIN). The package brings its own Python, the site's libraries, the official 7-Zip and
# the launcher's installer for the Download page; the data (accounts, plays, backups, settings) is in the data folder
# beside it, which every version uses. Run again, or a newer release's, it unpacks this version's package first and
# starts it once (--version), while the running server goes on; only then it stops the server it finds running, puts
# the new package in place and starts it again. A step that fails before the stop (a download, a checksum, a package
# that does not start on this machine) leaves the running server as it was, and says so. An install made by an older
# release's script (with a Python environment of its own) is taken over the same way, its data kept. A first install
# (no command there before) ends with the server running: the owner's account asked for at the terminal when there is
# one (the script itself comes through curl's pipe, so the questions go to /dev/tty), none made without one (setup then
# says the one command that makes it), then the server started, its banner naming the site's and the admin pages'
# addresses.
#
#   sh -s -- --uninstall      (after the pipe's sh: the server stopped, the program removed, the data kept)
#
# Needs curl, tar and gzip; on Linux, the GNU C library (glibc 2.28 or newer: Debian 10, Ubuntu 20.04, RHEL 8 and
# newer). Everything is in functions, called on the last line: a shell reads a script from a pipe as it goes, so
# nothing runs from a download cut short.
set -eu

VERSION=@VERSION@
REPO=kanggu12/openDMT3
# Where the release's files come from; OPENDMT3_SERVER_FILES names a folder of them instead (the install's tests).
FILES=${OPENDMT3_SERVER_FILES:-https://github.com/$REPO/releases/download/v$VERSION}

say() { printf '%s\n' "$*"; }
die() { printf 'opendmt3-server install: %s\n' "$*" >&2; exit 1; }

# Whether the system is shown in Korean, as programs read it: LANGUAGE's first language, else LC_ALL, LC_MESSAGES, then
# LANG; the first one set decides (the server reads it the same way: opendmt3/core/language.py).
korean() {
  for value in "${LANGUAGE:-}" "${LC_ALL:-}" "${LC_MESSAGES:-}" "${LANG:-}"; do
    [ -n "$value" ] || continue
    case ${value%%:*} in ko | ko_* | ko-* | ko.*) return 0 ;; esac
    return 1
  done
  return 1
}

# A line of this install in the system's language (KO set by main: Korean, else English), in the site's own terms: its
# key, then the values its words take, in order (printf's %s).
t() {
  key=$1
  shift
  if [ -n "${KO:-}" ]; then
    case $key in
      no_system) f='%s용 패키지가 없습니다. Windows에서는 릴리스의 %s 파일을 쓰세요' ;;
      no_processor) f='%s용 패키지가 없습니다. 이 머신에서는 Python이 있는 저장소 사본에서 서버를 실행합니다(docs/server.md, With Python)' ;;
      no_glibc) f='패키지에는 GNU C 라이브러리(glibc)가 필요한데 이 Linux에는 없습니다. '\
'여기서는 Docker 이미지로 실행합니다(docs/server.md, With Docker)' ;;
      no_download) f='내려받지 못했습니다: %s' ;;
      no_file) f='없는 파일: %s (%s 안)' ;;
      removed) f='openDMT3 서버를 지웠습니다. 데이터는 %s 폴더에 남아 있습니다(그 폴더를 지우면 데이터도 지워집니다).' ;;
      need_curl) f='curl이 필요합니다. 설치한 뒤 다시 실행하세요' ;;
      need_tar) f='tar가 필요합니다. 설치한 뒤 다시 실행하세요' ;;
      into) f='openDMT3 서버 %s(%s) 설치 위치: %s' ;;
      no_sum) f='릴리스의 SHA-256 목록에 없는 파일: %s' ;;
      not_release) f='릴리스의 파일이 아닙니다(SHA-256이 다릅니다): %s. 다시 실행하세요' ;;
      unchanged) f='바뀐 것은 없습니다' ;;
      unchanged_running) f='바뀐 것은 없습니다. 서버는 그대로 실행 중입니다' ;;
      not_unpacked) f='풀 수 없습니다: %s. %s' ;;
      no_program) f='%s 안에 %s 파일이 없습니다. %s' ;;
      not_starting) f='패키지가 이 머신에서 시작되지 않습니다(%s). %s' ;;
      said_nothing) f='아무 말도 하지 않음' ;;
      not_stopped) f='실행 중인 서버가 멈추지 않았습니다(%s). %s' ;;
      not_in_place) f='새 버전을 %s에 넣지 못해 이전 버전으로 되돌렸습니다%s' ;;
      runs_again) f='. 이전 버전이 다시 실행 중입니다' ;;
      no_account) f='(계정을 만들지 않았습니다. 만들기: %s setup --admin BOSS)' ;;
      not_started) f='서버를 설치했지만 시작하지 못했습니다. 원인을 고친 뒤 %s start로 시작하세요.' ;;
      not_on_path) f='(%s 폴더가 PATH에 없습니다. PATH에 넣거나 전체 경로로 입력하세요)' ;;
      next) f='다음 할 일:' ;;
      next_start) f='  %s start                       서버를 백그라운드에서 시작' ;;
      next_catalog) f='  %s catalog PATH                클라이언트 데이터(폴더나 압축 파일)에서 곡 목록 읽기' ;;
      next_firewall) f='  %s firewall                    포트를 여는 명령 보기' ;;
      next_help) f='  %s --help                      모든 명령' ;;
      next_admin) f='  %s setup --admin-host 0.0.0.0  네트워크의 다른 PC에서도 관리 페이지 열기' ;;
      not_root) f='서버를 실행할 사용자로 실행하세요. root로는 실행하지 않습니다' ;;
      usage) f='사용법: sh %s [--uninstall]' ;;
    esac
  else
    case $key in
      no_system) f="no package for %s: on Windows, the release's %s" ;;
      no_processor) f="no package for %s: the server runs from a copy of the repository with Python there "\
"(docs/server.md, With Python)" ;;
      no_glibc) f="the package needs the GNU C library (glibc), which this Linux does not have: the Docker image runs "\
"here (docs/server.md, With Docker)" ;;
      no_download) f="could not download %s" ;;
      no_file) f="no %s in %s" ;;
      removed) f="The openDMT3 server is removed. Its data stays in %s (delete that folder to remove it too)." ;;
      need_curl) f="curl is needed: install it, then run this again" ;;
      need_tar) f="tar is needed: install it, then run this again" ;;
      into) f="openDMT3 server %s for %s into %s" ;;
      no_sum) f="the release's SHA-256 sums name no %s" ;;
      not_release) f="%s is not the release's (its SHA-256 differs): run this again" ;;
      unchanged) f="nothing was changed" ;;
      unchanged_running) f="nothing was changed: the server runs as it was" ;;
      not_unpacked) f="%s could not be unpacked; %s" ;;
      no_program) f="%s holds no %s; %s" ;;
      not_starting) f="the package does not start on this machine (%s); %s" ;;
      said_nothing) f="it said nothing" ;;
      not_stopped) f="the running server did not stop (%s); %s" ;;
      not_in_place) f="the new version could not be put in place in %s; the old one is back%s" ;;
      runs_again) f=" and runs again" ;;
      no_account) f="(no account made: %s setup --admin BOSS makes it)" ;;
      not_started) f="The server is installed, not started: %s start starts it once that is fixed." ;;
      not_on_path) f="(%s is not on PATH: add it, or type the whole path)" ;;
      next) f="Next:" ;;
      next_start) f="  %s start                       the server, in the background" ;;
      next_catalog) f="  %s catalog PATH                the song list from your client data (a folder or an archive)" ;;
      next_firewall) f="  %s firewall                    the commands that open its ports" ;;
      next_help) f="  %s --help                      every command" ;;
      next_admin) f="  %s setup --admin-host 0.0.0.0  the admin pages for the other PCs of the network too" ;;
      not_root) f="run this as the user who runs the server, not as root" ;;
      usage) f="usage: sh %s [--uninstall]" ;;
    esac
  fi
  # The format is this script's own (no value of anyone else's goes into it); the values come after it.
  # shellcheck disable=SC2059
  printf "$f" "$@"
}

# This machine as the release's files name it: linux or macos, then x64 (what uname calls x86_64) or arm64 (Linux's
# aarch64 too). Anything else has no package.
target() {
  case "$(uname -s)" in
    Linux) system=linux ;;
    Darwin) system=macos ;;
    *) die "$(t no_system "$(uname -s)" "opendmt3-server-$VERSION-windows-installer.ps1")" ;;
  esac
  case "$(uname -m)" in
    x86_64 | amd64) processor=x64 ;;
    aarch64 | arm64) processor=arm64 ;;
    *) die "$(t no_processor "$(uname -m)")" ;;
  esac
  if [ "$system" = linux ] && ! getconf GNU_LIBC_VERSION >/dev/null 2>&1; then
    # musl (Alpine) and the like: the package's Python is built for the GNU C library.
    die "$(t no_glibc)"
  fi
  printf '%s-%s\n' "$system" "$processor"
}

# A file of the release, into $2: copied from the folder OPENDMT3_SERVER_FILES names, or downloaded from GitHub by
# HTTPS only (redirects too, TLS 1.2 or newer), so no downgrade on the way can hand over another package with its own
# sums.
fetch() {
  case $FILES in
    http*) curl --proto =https --proto-redir =https --tlsv1.2 -fsSL --connect-timeout 30 --retry 2 -o "$2" "$FILES/$1" \
             || die "$(t no_download "$FILES/$1")" ;;
    *) cp "$FILES/$1" "$2" || die "$(t no_file "$1" "$FILES")" ;;
  esac
}

# A SHA-256, by whichever program this system has (sha256sum on Linux, shasum on macOS).
sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

# The command, opendmt3-server, for the package in $1: the package's own program, with the install's data folder
# (OPENDMT3_DATA still wins), so every version finds the same data, and its own whole path, so the server's words name
# it as it can be typed (by its whole path while its folder is on no PATH).
write_command() {
  cat > "$BIN/opendmt3-server.new" <<EOF
#!/bin/sh
# The openDMT3 server $VERSION, installed by opendmt3-server-$VERSION-$system-installer.sh into $DIR.
OPENDMT3_DATA="\${OPENDMT3_DATA:-$DIR/data}"
OPENDMT3_SERVER_COMMAND="$BIN/opendmt3-server"
export OPENDMT3_DATA OPENDMT3_SERVER_COMMAND
exec "$1/opendmt3-server" "\$@"
EOF
  chmod 0755 "$BIN/opendmt3-server.new"
  # Renamed into place: the command is whole at every moment, the old or the new.
  mv "$BIN/opendmt3-server.new" "$BIN/opendmt3-server"
}

# What an older release's script left beside the data (its code, its Python environments, its 7-Zip), and the
# packages of other versions: no one's once this version is in place.
tidy() {
  for old in "$DIR/code" "$DIR/code.old" "$DIR/venv" "$DIR"/venv-* "$DIR/bin" "$DIR/bin.old" \
             "$DIR"/opendmt3-server-*; do
    [ "$old" = "$DIR/$name" ] || [ ! -e "$old" ] || rm -rf "$old"
  done
  rm -rf "$DIR/.incoming" "$DIR/.replaced"
}

uninstall() {
  if [ -x "$BIN/opendmt3-server" ]; then
    # The server stops by its own command, which started it.
    "$BIN/opendmt3-server" stop || true
  fi
  name=
  tidy
  rm -f "$BIN/opendmt3-server" "$BIN/opendmt3-server.old"
  say "$(t removed "$DIR/data")"
}

install() {
  # curl for the release's files (a folder of them needs none).
  command -v curl >/dev/null 2>&1 || [ "${FILES#http}" = "$FILES" ] \
    || die "$(t need_curl)"
  command -v tar >/dev/null 2>&1 || die "$(t need_tar)"
  key=$(target)
  system=${key%-*}
  name="opendmt3-server-$VERSION-$key"
  archive="$name.tar.gz"
  work=$(mktemp -d "${TMPDIR:-/tmp}/opendmt3-server.XXXXXX")
  trap 'rm -rf "$work"' EXIT
  say "$(t into "$VERSION" "$key" "$DIR")"
  fetch "$archive" "$work/$archive"
  fetch "opendmt3-$VERSION-sha256sums.txt" "$work/sha256sums.txt"
  # The package as the release made it, or nothing at all.
  want=$(grep "  $archive\$" "$work/sha256sums.txt" | cut -d' ' -f1)
  [ -n "$want" ] || die "$(t no_sum "$archive")"
  [ "$(sha256 "$work/$archive")" = "$want" ] \
    || die "$(t not_release "$archive")"
  mkdir -p "$DIR" "$BIN"
  # A first install: no command of any release's here yet (an older release's own counts as one), so the end sets the
  # server up and starts it. An install again, or an update, leaves a stopped server stopped.
  first=
  [ -e "$BIN/opendmt3-server" ] || first=yes
  # Whether a server runs now: it is stopped only once this version is unpacked and has started here, so a failure
  # before that leaves it running as it was. Its status says 0 when it runs and answers, 1 when it runs and does not
  # answer (yet), 3 when none runs.
  was_running=
  if [ -x "$BIN/opendmt3-server" ]; then
    code=0
    "$BIN/opendmt3-server" status >/dev/null 2>&1 || code=$?
    case $code in 0 | 1) was_running=yes ;; esac
  fi
  unchanged=$(t unchanged)
  [ -z "$was_running" ] || unchanged=$(t unchanged_running)
  # This version's package unpacked beside the installed ones (on the same disk, so putting it in place is a rename),
  # then started once: a package this machine cannot run stops here.
  rm -rf "$DIR/.incoming" && mkdir -p "$DIR/.incoming"
  tar -xzf "$work/$archive" -C "$DIR/.incoming" \
    || { rm -rf "$DIR/.incoming"; die "$(t not_unpacked "$archive" "$unchanged")"; }
  new="$DIR/.incoming/$name"
  [ -x "$new/opendmt3-server" ] \
    || { rm -rf "$DIR/.incoming"; die "$(t no_program "$archive" "$name/opendmt3-server" "$unchanged")"; }
  # It must answer with its own version: anything else (a loader's error, nothing at all) is a package this machine
  # does not run.
  started=$("$new/opendmt3-server" --version 2>&1) || true
  if [ "$started" != "openDMT3 server $VERSION" ]; then
    rm -rf "$DIR/.incoming"
    die "$(t not_starting "${started:-$(t said_nothing)}" "$unchanged")"
  fi
  # Now the running server stops, by its own command, and starts again at the end on the new version; one that does
  # not stop is left as it is, with nothing changed.
  if [ -n "$was_running" ] && ! "$BIN/opendmt3-server" stop; then
    rm -rf "$DIR/.incoming"
    die "$(t not_stopped "$BIN/opendmt3-server stop" "$unchanged")"
  fi
  # The same version installed before (an install run again) is set aside, and the command kept, until the new ones
  # are in place: put back if that fails, and the old server started again.
  rm -rf "$DIR/.replaced" && mkdir -p "$DIR/.replaced"
  [ ! -d "$DIR/$name" ] || mv "$DIR/$name" "$DIR/.replaced/$name"
  rm -f "$BIN/opendmt3-server.old"
  [ ! -f "$BIN/opendmt3-server" ] || cp "$BIN/opendmt3-server" "$BIN/opendmt3-server.old"
  if ! { mv "$new" "$DIR/$name" && write_command "$DIR/$name"; }; then
    rm -rf "$DIR/$name"
    [ ! -d "$DIR/.replaced/$name" ] || mv "$DIR/.replaced/$name" "$DIR/$name"
    [ ! -f "$BIN/opendmt3-server.old" ] || mv "$BIN/opendmt3-server.old" "$BIN/opendmt3-server"
    [ -z "$was_running" ] || "$BIN/opendmt3-server" start
    again=
    [ -z "$was_running" ] || again=$(t runs_again)
    die "$(t not_in_place "$DIR" "$again")"
  fi
  rm -f "$BIN/opendmt3-server.old"
  tidy
  "$BIN/opendmt3-server" --version
  # The command as the person types it next: by name when its folder is on PATH, else by its whole path.
  case ":$PATH:" in
    *":$BIN:"*) cmd=opendmt3-server ;;
    *) cmd="$BIN/opendmt3-server" ;;
  esac
  started=
  if [ -n "$was_running" ]; then
    "$BIN/opendmt3-server" start
    started=yes
  elif [ -n "$first" ]; then
    # The owner's account before the first start, asked at the terminal when there is one: this script's own input
    # is curl's pipe, so the questions read /dev/tty, and setup asks only when its output is a terminal too. With none
    # (a script, a CI job), setup makes no account and says the one command that makes it. Data kept from an earlier
    # install that has accounts is asked nothing.
    if [ -t 1 ] && (exec </dev/tty) 2>/dev/null; then
      "$BIN/opendmt3-server" setup </dev/tty || say "$(t no_account "$cmd")"
    else
      "$BIN/opendmt3-server" setup </dev/null || true
    fi
    # Started in the background; its banner names the players' address, this PC's, the admin pages' and the game's
    # port (and, with no account yet, the page that makes it). A start that fails says why, and the install stands.
    if "$BIN/opendmt3-server" start; then
      started=yes
    else
      say "$(t not_started "$cmd")"
    fi
  fi
  say ""
  [ "$cmd" = opendmt3-server ] || say "$(t not_on_path "$BIN")"
  say "$(t next)"
  # A server this install did not start (one stopped before an update, or a start that failed).
  [ -n "$started" ] || say "$(t next_start "$cmd")"
  # The song list by the one command every guide names for it, as setup's own line does.
  say "$(t next_catalog "$cmd")"
  say "$(t next_firewall "$cmd")"
  say "$(t next_help "$cmd")"
  say "$(t next_admin "$cmd")"
  if [ -n "$started" ]; then
    # Last, the site's and the admin pages' addresses in the server's own words (its ports and reach as kept).
    "$BIN/opendmt3-server" status 2>/dev/null \
      | sed -n -e '/^Players: /p' -e '/^The admin pages: /p' -e '/^플레이어 사이트: /p' -e '/^관리 페이지: /p'
  fi
}

main() {
  # The language this install speaks in: the system's (Korean, else English).
  KO=
  if korean; then KO=yes; fi
  DIR=${OPENDMT3_SERVER_DIR:-$HOME/.local/share/opendmt3-server}
  BIN=${OPENDMT3_SERVER_BIN:-$HOME/.local/bin}
  [ "$(id -u)" -ne 0 ] || [ -n "${OPENDMT3_SERVER_AS_ROOT:-}" ] || die "$(t not_root)"
  case "${1:-}" in
    --uninstall) uninstall ;;
    "") install ;;
    *) die "$(t usage "$0")" ;;
  esac
}

main "$@"
