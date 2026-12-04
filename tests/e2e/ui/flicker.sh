#!/bin/bash
# What the launcher's window shows between one state and the next (flicker.py), run by Windows' Python and Tk under Wine on
# a virtual screen whose memory this PC's Python reads (numpy and Pillow). No network; nothing reaches the person's screen.
#
#   tests/e2e/ui/flicker.sh OUT_DIR [LANG] [PAGES] [SCALE]
#
# Uses the image packaging/windows/build.sh makes (opendmt3-winbuild:local), as run_wine.sh does.
set -u
OUT=$(realpath -m "${1:?usage: tests/e2e/ui/flicker.sh OUT_DIR [LANG] [PAGES] [SCALE]}")
LANG_=${2:-en}; PAGES=${3:-}; SCALE=${4:-100}
REPO=${OPENDMT3_REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
PYTHON=${PYTHON:-python3}
docker image inspect opendmt3-winbuild:local >/dev/null 2>&1 || { echo "no opendmt3-winbuild:local: run packaging/windows/build.sh first"; exit 2; }
mkdir -p "$OUT/screen"; chmod 777 "$OUT" "$OUT/screen"; rm -f "$OUT/marks.txt" "$OUT"/*.png "$OUT"/screen/*
"$REPO/packaging/windows/sevenzip.sh" "$OUT" >/dev/null || { echo "FAIL: no 7-Zip for Windows (packaging/windows/sevenzip.sh)"; exit 2; }
NAME=${OPENDMT3_E2E_NAME:-odt3-flicker}-$$
trap 'docker rm -f "$NAME" >/dev/null 2>&1' EXIT
DPI=$((96 * SCALE / 100)); W=$((1180 * SCALE / 100)); H=$((760 * SCALE / 100))
docker run -d --rm --name "$NAME" --network none -e OPENDMT3_VIRTUAL_DISPLAY=1 -e PYTHONDONTWRITEBYTECODE=1 \
  -e 'OPENDMT3_7ZIP=Z:\out\7zip\7z.exe' -v "$REPO:/src:ro" -v "$OUT:/out" opendmt3-winbuild:local bash -c "
    export WINEDEBUG=-all DISPLAY=:99
    Xvfb :99 -screen 0 ${W}x$((H + 40))x24 -fbdir /out/screen -nolisten tcp >/dev/null 2>&1 &
    sleep 1; chmod 666 /out/screen/*
    wine reg add 'HKCU\\Control Panel\\Desktop' /v LogPixels /t REG_DWORD /d $DPI /f >/dev/null 2>&1
    wine reg add 'HKLM\\System\\CurrentControlSet\\Hardware Profiles\\Current\\Software\\Fonts' /v LogPixels /t REG_DWORD /d $DPI /f >/dev/null 2>&1
    wineserver -w
    cd /src && timeout 1400 wine 'C:\\python\\python.exe' tests/e2e/ui/flicker.py drive --marks 'Z:\\out\\marks.txt' \
      --lang $LANG_ --size ${W}x${H} --pages '$PAGES'
  " >/dev/null || exit 2
docker logs -f "$NAME" > "$OUT/drive.log" 2>&1 &
"$PYTHON" "$REPO/tests/e2e/ui/flicker.py" watch --screen "$OUT/screen/Xvfb_screen0" --marks "$OUT/marks.txt" \
  --out "$OUT" --size ${W}x${H}
