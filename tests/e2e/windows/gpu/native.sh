#!/bin/bash
# The native rate (native/cardreader/native.c: the song states at the display's refresh) against 60, on either renderer
# (OPENDMT3_WINE_GPU=1 for this PC's GPU, gpu.sh): runs of gpu/holds.sh's play (the guest's tutorial, then a song; no
# holds), each plain note pressed on its time (native/cardreader/press.c), the watch's rows a frame
# (native/cardreader/watch.c: the state, the song HUD's phase, song visual players' frames, the judge's counts):
#   60    a display that says no rate (the virtual screen's): every state at 60
#   RATE  for each of RATES, the display at RATE Hz (OPENDMT3_REFRESH, the virtual screen's measuring rate): the song
#         states at RATE
# native.py then judges each rate's run against the one at 60: the rate each ran at, every sequence the game steps a
# frame at a time in a song as long at RATE as at 60 within a frame of each, the song's end from its music's start the
# same, its counts by level and longest combo the same, the judge's windows the same (every note at the same level or
# at the one its own judged distance gives) and each press read no later after its time (a client of another build:
# every state at 60 said once, the smooth line on above 61 Hz with VSync). RATES is "120" unless given
# (empty: the run at 60 alone; a rate may be a display's exact one, 119.88, given to the virtual screen as a real one
# gives it; one under 62 runs every state at 60, as such a display does). RUN60, an earlier run's folder at 60, is
# judged against in place of a new one (a rate's run made again). NATIVE_VARS, VAR=VALUE words for every run beyond
# these (OPENDMT3_VBLANK=wait, OPENDMT3_REFRESH_EXACT=off, OPENDMT3_REFRESH_AT=SECONDS:HZ: the display's rate changes
# during the run, judged at both rates); NATIVE_MINIMISE, holds.sh's MINIMISE for every run (the game minimised that
# many seconds into the song's music and brought back, holds.sh judging the hold: give the run at 60 the same).
# OPENDMT3_E2E_NOOP=1 on the CPU image (holds.sh) lets the game's own work, not llvmpipe's, set its speed; VSYNC=off
# (holds.sh) runs every run with the game's own VSync off.
#
#   [RATES="120 144 240"] [RUN60=DIR] [NATIVE_VARS="VAR=VALUE ..."] [NATIVE_MINIMISE=SECONDS] [VSYNC=off]
#   [OPENDMT3_WINE_GPU=1] [OPENDMT3_E2E_NOOP=1] [OPENDMT3_E2E_CPUS=N] [OPENDMT3_E2E_NAME=odt3-native]
#     tests/e2e/windows/gpu/native.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS]
#
# The arguments are holds.sh's. Exit 0 when every run played the song to its end and native.py's every line holds for
# every rate.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=${1:?usage: native.sh GAME_PARENT BUILD_DIR OUT_DIR [LINK_SOURCE] [WINE_DLLS]}
BUILD=${2:?}
OUT=$(realpath -m "${3:?}")
LINKS=${4:-}
DLLS=${5:-}
RATES=${RATES-120}
export OPENDMT3_E2E_NAME=${OPENDMT3_E2E_NAME:-odt3-native}
mkdir -p "$OUT"
# The watch's items: the state's class table, the song HUD's phase (a float the game steps each draw), four of the
# song's visual players' frames (the score player's at +0x654, the song HUD's at +0x84, +0x88, +0x154; each player's
# table checked), the judge's counts by level (0 to 6) and its longest combo, then one player's drawn values and lists.
M="80dad8>14"
ITEMS="st=$M>0:x32;hud=198327b0:f32"
ITEMS="$ITEMS;sp654=$M>5c@766474>654>b294@7a56b0"
for off in 84 88 154; do ITEMS="$ITEMS;ui$off=$M>5c@766474>650>$off@7682d4>b294@7a56b0"; done
lv=0
for off in 25c 260 264 268 26c 270 274; do ITEMS="$ITEMS;j$lv=$M>58@766474>$off"; lv=$((lv + 1)); done
ITEMS="$ITEMS;maxc=$M>58@766474>230"
# One HUD player's drawn values (its block at +0xc, the drawn ones at +0x3a00 there, 0x74 a layer): layers 0 to 3, their
# values 0 and 1 (where), 22 and 25 (colour), and what it carries (its four lists' first and end, and the first one's
# class table), for native.py's drawn and carried lines.
P84="$M>5c@766474>650>84@7682d4"
for layer in 0 1 2 3; do
  for value in 0 1 22 25; do
    ITEMS="$ITEMS;ui84_d${layer}_$value=$P84>$(printf %x $((0xc + 0x3a00 + layer * 0x74 + value * 4)))@7a56b0:f32"
  done
done
k=0
for list in b2fc b314 b32c b344; do
  end=$(printf %x $((0x$list + 4)))
  ITEMS="$ITEMS;ui84_l${k}_b=$P84>$list@7a56b0:x32;ui84_l${k}_e=$P84>$end@7a56b0:x32"
  ITEMS="$ITEMS;ui84_l${k}_t=$P84>$list@7a56b0>0>0:x32"
  k=$((k + 1))
done
code=0
# One run: its name (its folder under OUT_DIR), then the layer's variables on top of holds.sh's.
run() {
  local name=$1
  shift
  echo "$(date +%T) native: the $name run"
  # Five seconds more after the song's music stops: its state ends half a second after it, its results then read.
  # The caller's words for every run (NATIVE_VARS), each one a VAR=VALUE.
  # The run at 60 judged against (REF set) keeps its display without a rate: no rate for it to change to.
  local extra=() word
  for word in ${NATIVE_VARS:-}; do
    [ -n "${REF:-}" ] && [ "${word%%=*}" = OPENDMT3_REFRESH_AT ] && continue
    extra+=("$word")
  done
  if ! HOLDS= TUT_HOLDS= MINIMISE=${NATIVE_MINIMISE:-} AFTER_S=5 bash "$HERE/holds.sh" "$SRC" "$BUILD" "$OUT/$name" \
      "$LINKS" "$DLLS" OPENDMT3_PRESS_LATE=0 'OPENDMT3_WATCH=Z:\out\watch.csv' "OPENDMT3_WATCH_ITEMS=$ITEMS" \
      "${extra[@]}" "$@" > "$OUT/$name.txt" 2>&1; then
    tail -5 "$OUT/$name.txt"
    # With a minimise, holds.sh's exit is its hold's judgement too.
    echo "FAIL: the $name run did not play the tutorial and the song to their ends${NATIVE_MINIMISE:+ or hold}"
    return 1
  fi
  # The layer's lines on the rate: the native rate's, the display's changes, the smooth line's start or why none.
  local said="^[0-9]+ (native: (turned|song states|every state|a song state|out of)|display: the game's screen now"
  said="$said|smooth line: (the game's frames|.*no smooth line))"
  grep -E "$said" "$OUT/$name/ingame.log" | sed 's/^/  /'
}
# The rate a run's display changes to (OPENDMT3_REFRESH_AT=SECONDS:HZ in NATIVE_VARS), for native.py: none unless given.
THEN=$(printf '%s\n' ${NATIVE_VARS:-} | sed -n 's/^OPENDMT3_REFRESH_AT=[^:]*://p' | tail -1)
# The run at 60 the rates are judged against: an earlier one when given, else made now.
if [ -n "${RUN60:-}" ]; then
  R60=$(realpath "$RUN60")
  [ -f "$R60/watch.csv" ] || { echo "FAIL: no watch.csv in $R60 (RUN60)"; exit 1; }
else
  REF=1 run 60 || exit 1
  R60=$OUT/60
fi
for rate in $RATES; do
  # A display at 60 (one whose rate then changes) beside this folder's own run at 60: a name of its own.
  name=$rate
  [ "$rate" = 60 ] && [ "$R60" = "$OUT/60" ] && name=60-display
  if run "$name" "OPENDMT3_REFRESH=$rate"; then
    python3 "$HERE/native.py" "$R60" "$OUT/$name" "$rate" $THEN | tee "$OUT/native-$name.txt" | grep -v "^ok" || true
    grep -qx PASS "$OUT/native-$name.txt" || code=1
  else
    code=1
  fi
done
exit $code
