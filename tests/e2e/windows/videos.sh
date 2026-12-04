#!/bin/bash
# The game's own videos decoded ahead of time (native/cardreader/video.c) against the same videos decoded as the client does,
# with the game's own Bink under Wine: every plane of every picture the same to the byte (ingame/videos_probe.c). The videos
# are read out of the client data's archives into a folder of the container's, which goes with it. No network, no screen.
#
#   tests/e2e/windows/videos.sh GAME_PARENT OUT_DIR [HOW_MANY]
# GAME_PARENT is a folder holding the client data up to four levels down (read only); HOW_MANY videos of different archives
# (12), the same ones at every run.
set -u
SRC=$(realpath "${1:?usage: videos.sh GAME_PARENT OUT_DIR [HOW_MANY]}")
OUT=$(realpath -m "${2:?}")
MANY=${3:-12}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
BINK=$(find "$SRC" -maxdepth 6 -iname "binkw32.dll" | head -1)
[ -n "$BINK" ] || { echo "FAIL: no binkw32.dll under $SRC"; exit 1; }
rm -rf "$OUT"
mkdir -p "$OUT/probe"
trap 'rm -rf "$OUT/probe"' EXIT
docker run --rm --network none -v "$HERE/ingame:/src:ro" -v "$REPO/native/cardreader:/layer:ro" -v "$OUT/probe:/out" \
  opendmt3-mingw:local sh -c 'i686-w64-mingw32-gcc -O2 -s -static -Wall -I/layer -o /out/videos_probe.exe \
    /src/videos_probe.c /layer/video.c && chmod 0644 /out/videos_probe.exe' || { echo "FAIL: the probe did not build"; exit 1; }
cp "$BINK" "$OUT/probe/binkw32.dll"
chmod 0644 "$OUT/probe/binkw32.dll"
PYTHONPATH="$REPO" python3 - "$(dirname "$BINK")" "$OUT/probe" "$MANY" <<'PY' || { echo "FAIL: no videos read out of the client data"; exit 1; }
import glob, os, sys
from opendmt3.core import game as g
from opendmt3.core.formats import pak
game, out, many = sys.argv[1], sys.argv[2], int(sys.argv[3])
table = g.Game(game).table()
found = []

for path in sorted(glob.glob(os.path.join(game, "pack", "*.pak"))):
    with pak.Pak(path, table) as archive:
        videos = sorted((e for e in archive.entries if e.name.lower().endswith(".bik")), key=lambda e: e.name.lower())
        if videos:
            found.append((path, videos[len(videos) // 2].name))
# Spread over the archives: the screens' and the songs'.
step = max(1.0, len(found) / float(many))
for n in range(min(many, len(found))):
    path, name = found[int(n * step)]
    with pak.Pak(path, table) as archive:
        entry = [e for e in archive.entries if e.name == name][0]
        with open(os.path.join(out, "%02d.bik" % n), "wb") as f:
            f.write(archive.read(entry))
sys.exit(0 if found else 1)
PY
C=${OPENDMT3_E2E_NAME:-opendmt3-videos}-$$
docker run --rm --name "$C" --network none -v "$OUT/probe:/w" opendmt3-wine:local bash -c '
  export WINEPREFIX=/p DISPLAY=:99 WINEDLLOVERRIDES="mscoree,mshtml=" WINEDEBUG=-all
  mkdir -p /p
  Xvfb :99 -screen 0 640x480x24 -nolisten tcp >/dev/null 2>&1 &
  sleep 1
  wineboot -i >/dev/null 2>&1; wineserver -w
  cd /w && timeout 900 wine videos_probe.exe *.bik
  code=$?
  wineserver -k
  exit $code' > "$OUT/videos.txt" 2>/dev/null
code=$?
tail -n 20 "$OUT/videos.txt"
[ "$code" = 0 ] || { echo "FAIL: the videos decoded ahead are not the client's own"; exit 1; }
echo "PASS: the game's videos decoded ahead are the client's own, every picture to the byte"
