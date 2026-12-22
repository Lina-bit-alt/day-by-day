#!/bin/bash
# Day by Day – neue Version direkt aus GitHub bauen und installieren.
#
# Aufruf (eine Zeile im Terminal):
#   curl -fsSL https://raw.githubusercontent.com/Lina-bit-alt/day-by-day/v38-lern-engine/bauen.sh | bash
#
# Warum so? Dateien, die per Browser oder als ZIP geladen werden, markiert macOS als „aus dem Internet“.
# Nicht von Apple geprüfte Skripte und Apps werden dann blockiert („zsh: killed“ bzw. „… nicht geöffnet“).
# Was curl lädt, bekommt diese Markierung nicht – deshalb läuft der Bau hier ohne Sperre.
#
# Ablauf: Quellcode laden → Download-Version (DMG) bauen → DMG in „Downloads“ ablegen
#         → App in „Programme“ installieren → App öffnen. Persönliche Daten bleiben unverändert.
#
# Optionen (nach „bash -s --“):
#   nur-dmg            baut nur die DMG und legt sie in „Downloads“, installiert nichts
#   zweig NAME         anderen GitHub-Zweig verwenden (Standard: v38-lern-engine)
# Beispiel:  curl -fsSL …/bauen.sh | bash -s -- nur-dmg

REPO="Lina-bit-alt/day-by-day"
WORK=""; MNT=""
cleanup() {
    if [[ -n "$MNT" ]]; then hdiutil detach "$MNT" -quiet >/dev/null 2>&1 || true; fi
    if [[ -n "$WORK" ]]; then rm -rf "$WORK"; fi
}
trap cleanup EXIT

main() {
    set -euo pipefail
    local BRANCH="v38-lern-engine" INSTALL=1 APPNAME="Day by Day"
    while [[ $# -gt 0 ]]; do
        case "$1" in
            nur-dmg) INSTALL=0; shift;;
            zweig) BRANCH="${2:?Bitte den Namen des Zweigs angeben.}"; shift 2;;
            *) echo "Unbekannte Option: $1"; exit 1;;
        esac
    done

    say()  { printf '%s\n' "$*"; }
    fail() { printf '\n✗ %s\n' "$*"; exit 1; }

    say ""
    say "Day by Day · Neue Version bauen"
    say "==============================="
    [[ "$(uname -s)" == "Darwin" ]] || fail "Läuft nur auf dem Mac."
    [[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 12 ]] || fail "Braucht macOS 12 oder neuer."
    if [[ $INSTALL -eq 1 ]] && pgrep -x DayByDay >/dev/null 2>&1; then
        fail "Day by Day ist gerade geöffnet. Bitte zuerst mit Cmd+Q beenden und die Zeile dann noch einmal einfügen."
    fi

    WORK="$(mktemp -d /tmp/daybyday-bauen.XXXXXX)"
    say "→ Lade den Quellcode (Zweig $BRANCH) …"
    curl -fL --progress-bar "https://codeload.github.com/$REPO/tar.gz/refs/heads/$BRANCH" -o "$WORK/quelle.tgz" \
        || fail "Der Quellcode konnte nicht geladen werden. Bitte Internetverbindung prüfen."
    tar -xzf "$WORK/quelle.tgz" -C "$WORK"
    local SRC; SRC="$(find "$WORK" -mindepth 1 -maxdepth 1 -type d | head -1)"
    [[ -f "$SRC/Download-Version-bauen.command" ]] || fail "Der geladene Quellcode ist unvollständig."
    xattr -dr com.apple.quarantine "$SRC" 2>/dev/null || true

    say "→ Baue die Download-Version (dauert einige Minuten) …"
    say ""
    if { : </dev/tty; } 2>/dev/null; then DBD_NO_OPEN=1 bash "$SRC/Download-Version-bauen.command" </dev/tty
    else DBD_NO_OPEN=1 bash "$SRC/Download-Version-bauen.command"; fi

    local BUILT; BUILT="$(ls -t "$SRC/Fertige Download-Version/"*.dmg 2>/dev/null | head -1 || true)"
    [[ -n "$BUILT" ]] || fail "Es wurde keine DMG erstellt."
    local TARGET_DIR="$HOME/Downloads"; mkdir -p "$TARGET_DIR"
    local DMG="$TARGET_DIR/$(basename "$BUILT")"
    cp -f "$BUILT" "$DMG"
    say ""
    say "✓ DMG liegt in „Downloads“: $(basename "$DMG")"
    say "  Diese Datei kannst du bei GitHub als Release hochladen."

    if [[ $INSTALL -eq 0 ]]; then open -R "$DMG" || true; return; fi

    say "→ Installiere …"
    MNT="$WORK/mnt"; mkdir -p "$MNT"
    hdiutil attach "$DMG" -nobrowse -readonly -noautoopen -mountpoint "$MNT" -quiet \
        || fail "Die DMG konnte nicht geöffnet werden."
    [[ -d "$MNT/$APPNAME.app" ]] || fail "Die DMG ist unvollständig."
    local DEST
    if [[ -w /Applications ]]; then DEST="/Applications"; else DEST="$HOME/Applications"; mkdir -p "$DEST"; fi
    rm -rf "$DEST/.$APPNAME.app.new"
    ditto "$MNT/$APPNAME.app" "$DEST/.$APPNAME.app.new"
    xattr -dr com.apple.quarantine "$DEST/.$APPNAME.app.new" 2>/dev/null || true
    rm -rf "$DEST/$APPNAME.app"
    mv "$DEST/.$APPNAME.app.new" "$DEST/$APPNAME.app"

    say ""
    say "✓ Installiert: $DEST/$APPNAME.app"
    say "  Deine Daten bleiben erhalten. Das Terminal-Fenster kannst du jetzt schließen."
    say ""
    open "$DEST/$APPNAME.app"
}

main "$@"
