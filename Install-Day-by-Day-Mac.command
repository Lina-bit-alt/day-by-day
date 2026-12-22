#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
SOURCE="$PWD"
APP_HOME="$HOME/Library/Application Support/Day by Day Neustart"
RUNTIME="$APP_HOME/AnkiEngine-runtime/venv/bin/python"
DEST="$HOME/Applications"
APP="$DEST/Day by Day Neustart.app"
VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$(cd "$(dirname "$0")" && pwd)/Info.plist" 2>/dev/null || echo 38.1)"
BUILD=""
finish_error() {
    code=$?
    if [[ $code -ne 0 ]]; then
        echo
        echo "Die Installation wurde nicht abgeschlossen (Fehler $code)."
        echo "Deine Planer-, Dokument- und Anki-Daten wurden nicht verändert."
        echo "Bitte notiere die angezeigte Fehlermeldung."
        if [[ -n "$BUILD" ]]; then echo "Unfertiger App-Build: $BUILD"; fi
    fi
}
trap finish_error EXIT
echo "Day by Day · Native Mac-App V$VERSION"
echo "Installiert nur die App und ihre Laufzeitumgebung. Es werden keine persönlichen Inhalte auf diesen Mac übertragen."
if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "Dieser Installer ist ausschließlich für macOS."; exit 1
fi
MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
if [[ "$MAJOR" -lt 12 ]]; then echo "macOS 12 oder neuer erforderlich."; exit 1; fi
if ! xcode-select -p >/dev/null 2>&1 || ! xcrun --find swiftc >/dev/null 2>&1; then
    echo "Es fehlen die Apple Command Line Tools. macOS öffnet jetzt den Installationsdialog. Nach der Installation bitte diese Datei erneut starten."
    xcode-select --install || true
    exit 1
fi
if [[ ! -f "$SOURCE/main.swift" || ! -f "$SOURCE/Info.plist" || ! -f "$SOURCE/DayByDay.entitlements" || ! -f "$SOURCE/DayByDay.icns" || ! -f "$SOURCE/engine/server.py" || ! -f "$SOURCE/engine/day-by-day-funktionsvorschau-v37.html" || ! -f "$SOURCE/Day-by-Day-Demo.html" ]]; then
    echo "Der Installationsordner ist unvollständig. Bitte die ZIP vollständig entpacken."; exit 1
fi
mkdir -p "$DEST"
# Separate runtime for the clean edition. No changes to the former app or its data.
if [[ ! -x "$RUNTIME" ]]; then
    PY=""
    export PATH="/Library/Frameworks/Python.framework/Versions/3.12/bin:/Library/Frameworks/Python.framework/Versions/3.13/bin:/usr/local/bin:/opt/homebrew/bin:$PATH"
    for candidate in python3.12 python3.13 python3.11 python3.10 python3; do
        if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; assert (3,10) <= sys.version_info[:2] < (3,15)' 2>/dev/null; then PY="$(command -v "$candidate")"; break; fi
    done
    if [[ -z "$PY" ]]; then echo "Bitte Python 3.12 (macOS-Installer) von https://www.python.org/downloads/macos/ installieren. Danach diese Datei erneut starten."; exit 1; fi
    mkdir -p "$APP_HOME/AnkiEngine-runtime"
    "$PY" -m venv "$APP_HOME/AnkiEngine-runtime/venv"
fi
if ! "$RUNTIME" -c 'from importlib.metadata import version; import anki, jwt, cryptography; assert version("anki")=="26.11"' 2>/dev/null; then
    echo "Installiere die benötigte Anki-Bibliothek in der vorhandenen Python-Umgebung …"
    "$RUNTIME" -m pip install -r "$SOURCE/engine/requirements.txt"
fi
# The clean edition must close its database before updating.
LOCK_FILE="$APP_HOME/AnkiEngine/.day-by-day-engine.lock"
if [[ -f "$LOCK_FILE" ]]; then
    if ! "$RUNTIME" -c 'import fcntl,sys; f=open(sys.argv[1],"r"); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)' "$LOCK_FILE" 2>/dev/null; then
        echo "Day by Day Neustart läuft noch. Bitte die App vollständig mit Cmd+Q beenden (ggf. das frühere Engine-Terminal mit Ctrl+C) und danach den Installer erneut starten."
        exit 1
    fi
fi
# Build in a temporary directory, then install only after compilation and verification.
BUILD="$(mktemp -d "$DEST/.daybyday-build.XXXXXX")"
BUNDLE="$BUILD/Day by Day Neustart.app"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources/engine"
cp "$SOURCE/Info.plist" "$BUNDLE/Contents/Info.plist"
cp "$SOURCE/DayByDay.icns" "$BUNDLE/Contents/Resources/DayByDay.icns"
cp "$SOURCE/Day-by-Day-Demo.html" "$BUNDLE/Contents/Resources/Day-by-Day-Demo.html"
for f in server.py editor_bridge.py zotero_bridge.py documents_store.py exams.py voice.py planner_store.py chatgpt_plan.py backup_bundle.py backup_manager.py restore_backup.py studip.py requirements.txt LICENSE.txt lernengine.py lernkern.py lernrender.py lerneditor.py anki_bruecke.py export_anki.py stock_notetypes.json day-by-day-funktionsvorschau-v37.html; do
    cp "$SOURCE/engine/$f" "$BUNDLE/Contents/Resources/engine/$f"
done
mkdir -p "$BUNDLE/Contents/Resources/engine/hintergruende"
cp "$SOURCE/engine/hintergruende/"*.jpg "$BUNDLE/Contents/Resources/engine/hintergruende/" 2>/dev/null || true
mkdir -p "$BUNDLE/Contents/Resources/engine/vendor"
cp "$SOURCE/engine/vendor/mathjax-tex-svg.js" "$SOURCE/engine/vendor/MATHJAX-LICENSE.txt" "$BUNDLE/Contents/Resources/engine/vendor/"
/usr/bin/plutil -lint "$BUNDLE/Contents/Info.plist"
echo "Erstelle das native macOS-Fenster …"
SDK="$(xcrun --sdk macosx --show-sdk-path)"
ARCH="$(uname -m)"
MACOSX_DEPLOYMENT_TARGET=12.0 xcrun swiftc -swift-version 5 -sdk "$SDK" -target "$ARCH-apple-macosx12.0" -O -framework AppKit -framework WebKit -framework EventKit -framework Quartz "$SOURCE/main.swift" -o "$BUNDLE/Contents/MacOS/DayByDay"
/usr/bin/codesign --force --sign - --timestamp=none --entitlements "$SOURCE/DayByDay.entitlements" "$BUNDLE"
/usr/bin/codesign --verify --strict "$BUNDLE"
# Only replace the clean edition itself; never replace the original app.
if [[ -e "$APP" ]]; then
    mkdir -p "$APP_HOME/Programm-Sicherungen"
    BACKUP="$APP_HOME/Programm-Sicherungen/Day by Day Neustart-$(date '+%Y%m%d-%H%M%S').app.backup"
    if [[ -e "$BACKUP" ]]; then echo "Backupdatei existiert bereits; Installation abgebrochen."; exit 1; fi
    mv "$APP" "$BACKUP"
    if ! mv "$BUNDLE" "$APP"; then mv "$BACKUP" "$APP"; exit 1; fi
    echo "Vorherige Mac-App gesichert: $BACKUP"
else
    mv "$BUNDLE" "$APP"
fi
rmdir "$BUILD"
BUILD=""
echo "Fertig installiert: $APP"
echo "Öffne Day by Day Neustart künftig direkt im Finder unter ~/Applications (Programme in deinem Benutzerordner)."
echo "Installierte Version: $(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist")"
open -n "$APP"
