#!/bin/bash
# Day by Day – baut die fertige Download-Version (DMG) für andere Nutzer.
# Läuft einmal auf deinem Mac. Ergebnis: "Fertige Download-Version/Day-by-Day-<Version>.dmg"
# Die DMG enthält eine fertige App mit eingebautem Python und Anki –
# für Apple Silicon und Intel. Nutzer müssen nichts im Terminal machen.
set -euo pipefail
cd "$(dirname "$0")"
SRC="$PWD"
APPNAME="Day by Day"
OUT="$SRC/Fertige Download-Version"
WORK="$(mktemp -d /tmp/daybyday-build.XXXXXX)"
cleanup() { rm -rf "$WORK"; }
fail() {
    code=$?
    if [[ $code -ne 0 ]]; then
        echo
        echo "Der Bau wurde nicht abgeschlossen (Fehler $code)."
        echo "Es wurde nichts an deiner installierten App oder deinen Daten verändert."
    fi
    cleanup
}
trap fail EXIT

echo "Day by Day · Download-Version bauen"
echo "==================================="

# --- Voraussetzungen ---------------------------------------------------------
[[ "$(uname -s)" == "Darwin" ]] || { echo "Nur auf einem Mac ausführbar."; exit 1; }
if ! xcrun --find swiftc >/dev/null 2>&1; then
    echo "Es fehlen die Apple Command Line Tools. macOS öffnet jetzt den Installationsdialog."
    echo "Nach der Installation diese Datei bitte erneut starten."
    xcode-select --install || true
    exit 1
fi
for f in main.swift Info.plist DayByDay.entitlements DayByDay.icns Day-by-Day-Demo.html \
         engine/server.py engine/requirements.txt engine/day-by-day-funktionsvorschau-v37.html engine/chatgpt_plan.py engine/vendor/mathjax-tex-svg.js \
         engine/lernengine.py engine/lernkern.py engine/lernrender.py engine/lerneditor.py engine/anki_bruecke.py engine/export_anki.py engine/stock_notetypes.json \
         "So installierst du Day by Day.txt"; do
    [[ -f "$SRC/$f" ]] || { echo "Datei fehlt: $f – bitte das Paket vollständig entpacken."; exit 1; }
done
VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$SRC/Info.plist")"
HOSTARCH="$(uname -m)"
echo "Version: $VERSION   ·   Dieser Mac: $HOSTARCH"

# --- 1. Eigenständiges Python für beide Mac-Typen laden ----------------------
echo
echo "1/5  Lade eigenständiges Python 3.12 (für Apple Silicon und Intel) …"
JSON="$(curl -fsSL https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest)"
asset_url() {  # $1 = aarch64 | x86_64
    local u
    for kind in install_only_stripped install_only; do
        u="$(printf '%s' "$JSON" | grep -oE "https://[^\"]*/cpython-3\.12\.[0-9]+(\+|%2B)[0-9]+-$1-apple-darwin-$kind\.tar\.gz" | head -1)"
        [[ -n "$u" ]] && { echo "$u"; return 0; }
    done
    return 1
}
for arch in arm64 x86_64; do
    [[ "$arch" == "arm64" ]] && pbs="aarch64" || pbs="x86_64"
    url="$(asset_url "$pbs")" || { echo "Python-Download für $arch nicht gefunden."; exit 1; }
    echo "     $arch: $(basename "$url")"
    mkdir -p "$WORK/runtime/$arch"
    curl -fL --progress-bar "$url" -o "$WORK/py-$arch.tar.gz"
    tar -xzf "$WORK/py-$arch.tar.gz" -C "$WORK/runtime/$arch"
    [[ -x "$WORK/runtime/$arch/python/bin/python3" ]] || { echo "Python-Archiv unerwartet aufgebaut."; exit 1; }
done

# --- 2. Anki-Bibliothek in beide Laufzeiten installieren ---------------------
echo
echo "2/5  Installiere die Anki-Bibliothek in beide Laufzeiten …"
[[ "$HOSTARCH" == "arm64" ]] && HOSTPY="$WORK/runtime/arm64/python/bin/python3" || HOSTPY="$WORK/runtime/x86_64/python/bin/python3"
for arch in arm64 x86_64; do
    PYROOT="$WORK/runtime/$arch/python"
    SITE="$(ls -d "$PYROOT"/lib/python3.*/site-packages | head -1)"
    "$HOSTPY" -m pip install --quiet --disable-pip-version-check --no-compile --upgrade \
        --only-binary=:all: --platform "macosx_12_0_$arch" --python-version 3.12 --implementation cp \
        --target "$SITE" -r "$SRC/engine/requirements.txt"
    # Nicht benötigte Teile entfernen, damit der Download kleiner wird
    LIB="$(dirname "$SITE")"
    rm -rf "$LIB/test" "$LIB/idlelib" "$LIB/tkinter" "$LIB/turtledemo" "$LIB/ensurepip" \
           "$PYROOT"/lib/tcl* "$PYROOT"/lib/tk* "$PYROOT"/lib/itcl* "$PYROOT"/lib/thread* \
           "$PYROOT/include" "$PYROOT/share"
    find "$PYROOT" -name "__pycache__" -type d -prune -exec rm -rf {} +
done
"$HOSTPY" -c 'from importlib.metadata import version; import anki; print("     Anki", version("anki"), "geprüft")'
if [[ "$HOSTARCH" == "arm64" ]] && arch -x86_64 /usr/bin/true 2>/dev/null; then
    arch -x86_64 "$WORK/runtime/x86_64/python/bin/python3" -c 'import anki; print("     Intel-Version geprüft")' || echo "     Hinweis: Intel-Version konnte hier nicht getestet werden."
fi

# --- 3. App-Programm für beide Mac-Typen kompilieren -------------------------
echo
echo "3/5  Kompiliere das Mac-Programm (Apple Silicon + Intel) …"
SDK="$(xcrun --sdk macosx --show-sdk-path)"
for arch in arm64 x86_64; do
    MACOSX_DEPLOYMENT_TARGET=12.0 xcrun swiftc -swift-version 5 -sdk "$SDK" -target "$arch-apple-macosx12.0" -O \
        -framework AppKit -framework WebKit -framework EventKit -framework Quartz "$SRC/main.swift" -o "$WORK/DayByDay-$arch"
done

# --- 4. App zusammensetzen und signieren --------------------------------------
echo
echo "4/5  Setze die App zusammen …"
BUNDLE="$WORK/app/$APPNAME.app"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources/engine"
lipo -create -output "$BUNDLE/Contents/MacOS/DayByDay" "$WORK/DayByDay-arm64" "$WORK/DayByDay-x86_64"
cp "$SRC/Info.plist" "$BUNDLE/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleName $APPNAME" -c "Set :CFBundleDisplayName $APPNAME" "$BUNDLE/Contents/Info.plist"
/usr/bin/plutil -lint "$BUNDLE/Contents/Info.plist" >/dev/null
cp "$SRC/DayByDay.icns" "$SRC/Day-by-Day-Demo.html" "$BUNDLE/Contents/Resources/"
for f in server.py editor_bridge.py zotero_bridge.py documents_store.py exams.py voice.py planner_store.py chatgpt_plan.py \
         backup_bundle.py backup_manager.py restore_backup.py studip.py requirements.txt LICENSE.txt \
         lernengine.py lernkern.py lernrender.py lerneditor.py anki_bruecke.py export_anki.py stock_notetypes.json \
         day-by-day-funktionsvorschau-v37.html; do
    cp "$SRC/engine/$f" "$BUNDLE/Contents/Resources/engine/$f"
done
mkdir -p "$BUNDLE/Contents/Resources/engine/hintergruende"
cp "$SRC/engine/hintergruende/"*.jpg "$BUNDLE/Contents/Resources/engine/hintergruende/" 2>/dev/null || true
mkdir -p "$BUNDLE/Contents/Resources/engine/vendor"
cp "$SRC/engine/vendor/mathjax-tex-svg.js" "$SRC/engine/vendor/MATHJAX-LICENSE.txt" "$BUNDLE/Contents/Resources/engine/vendor/"
cp -R "$WORK/runtime" "$BUNDLE/Contents/Resources/runtime"

echo "     Signiere (kostenlose Ad-hoc-Signatur) …"
find "$BUNDLE/Contents/Resources/runtime" -type f \( -perm -u+x -o -name '*.so' -o -name '*.dylib' \) -print0 |
while IFS= read -r -d '' f; do
    if file -b "$f" | grep -q 'Mach-O'; then /usr/bin/codesign --force --sign - --timestamp=none "$f" 2>/dev/null || true; fi
done
/usr/bin/codesign --force --sign - --timestamp=none --entitlements "$SRC/DayByDay.entitlements" "$BUNDLE"
/usr/bin/codesign --verify --strict "$BUNDLE"

# Kurztest: startet die eingebaute Engine?
"$BUNDLE/Contents/Resources/runtime/$HOSTARCH/python/bin/python3" -c 'import anki, orjson; print("     Eingebaute Engine startklar")'

# --- 5. DMG erstellen ----------------------------------------------------------
echo
echo "5/5  Erstelle die DMG …"
STAGE="$WORK/dmg"
mkdir -p "$STAGE" "$OUT"
cp -R "$BUNDLE" "$STAGE/"
ln -s /Applications "$STAGE/Programme"
cp "$SRC/So installierst du Day by Day.txt" "$STAGE/"
DMG="$OUT/Day-by-Day-$VERSION.dmg"
rm -f "$DMG"
hdiutil create -quiet -volname "$APPNAME $VERSION" -srcfolder "$STAGE" -fs HFS+ -format UDZO -imagekey zlib-level=9 "$DMG"

echo
echo "Fertig:  $DMG  ($(du -h "$DMG" | cut -f1))"
echo "Diese eine Datei kannst du jetzt hochladen und den Link weitergeben."
if [[ -z "${DBD_NO_OPEN:-}" ]]; then open "$OUT"; fi
