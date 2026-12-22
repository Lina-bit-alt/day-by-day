#!/bin/bash
# Day by Day – Installation und Update in einem Schritt.
# Aufruf:  curl -fsSL https://raw.githubusercontent.com/Lina-bit-alt/day-by-day/main/install.sh | bash
# Lädt die neueste Version von GitHub, installiert sie in „Programme“ und öffnet sie.
# Persönliche Daten werden dabei nicht verändert.

# Außerhalb von main, damit das Aufräumen beim Beenden die Pfade noch kennt.
TMP=""; MNT=""
cleanup() {
    if [[ -n "$MNT" ]]; then hdiutil detach "$MNT" -quiet >/dev/null 2>&1 || true; fi
    if [[ -n "$TMP" ]]; then rm -rf "$TMP"; fi
}
trap cleanup EXIT

main() {
    set -euo pipefail
    local REPO="Lina-bit-alt/day-by-day"
    local APPNAME="Day by Day"
    local DEST DMG_URL VERSION

    say()  { printf '%s\n' "$*"; }
    fail() { printf '\n✗ %s\n' "$*"; exit 1; }

    say ""
    say "Day by Day · Installation"
    say "========================="

    [[ "$(uname -s)" == "Darwin" ]] || fail "Day by Day läuft nur auf dem Mac."
    local MAJOR; MAJOR="$(sw_vers -productVersion | cut -d. -f1)"
    [[ "$MAJOR" -ge 12 ]] || fail "Day by Day braucht macOS 12 oder neuer. Dein Mac hat macOS $(sw_vers -productVersion)."

    if pgrep -x DayByDay >/dev/null 2>&1; then
        fail "Day by Day ist gerade geöffnet. Bitte zuerst mit Cmd+Q beenden und die Zeile dann noch einmal einfügen."
    fi

    say "→ Suche die neueste Version …"
    local JSON
    JSON="$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest")" \
        || fail "Keine Verbindung zu GitHub. Bitte Internetverbindung prüfen."
    DMG_URL="$(printf '%s' "$JSON" | grep -oE 'https://[^"]+\.dmg' | head -1 || true)"
    VERSION="$(printf '%s' "$JSON" | grep -oE '"tag_name": *"[^"]+"' | sed -E 's/.*"v?([^"]+)"$/\1/' | head -1 || true)"
    [[ -n "$DMG_URL" ]] || fail "Es ist gerade keine Version zum Download verfügbar. Bitte später erneut versuchen."

    TMP="$(mktemp -d /tmp/daybyday-install.XXXXXX)"
    MNT="$TMP/mnt"

    say "→ Lade Day by Day ${VERSION:+$VERSION }herunter …"
    curl -fL --progress-bar "$DMG_URL" -o "$TMP/app.dmg" || fail "Der Download ist fehlgeschlagen. Bitte erneut versuchen."

    say "→ Installiere …"
    mkdir -p "$MNT"
    hdiutil attach "$TMP/app.dmg" -nobrowse -readonly -noautoopen -mountpoint "$MNT" -quiet \
        || fail "Die heruntergeladene Datei konnte nicht geöffnet werden. Bitte erneut versuchen."
    [[ -d "$MNT/$APPNAME.app" ]] || fail "Die heruntergeladene Datei ist unvollständig."

    if [[ -w /Applications ]]; then DEST="/Applications"; else DEST="$HOME/Applications"; mkdir -p "$DEST"; fi
    rm -rf "$DEST/.$APPNAME.app.new"
    ditto "$MNT/$APPNAME.app" "$DEST/.$APPNAME.app.new"
    xattr -dr com.apple.quarantine "$DEST/.$APPNAME.app.new" 2>/dev/null || true
    rm -rf "$DEST/$APPNAME.app"
    mv "$DEST/.$APPNAME.app.new" "$DEST/$APPNAME.app"

    say ""
    say "✓ Day by Day ${VERSION:+$VERSION }ist installiert: $DEST/$APPNAME.app"
    say "  Du findest die App ab jetzt im Ordner „Programme“. Deine Daten bleiben erhalten."
    say "  Das Terminal-Fenster kannst du jetzt schließen."
    say ""
    open "$DEST/$APPNAME.app"
}

main "$@"
