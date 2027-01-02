#!/bin/bash
# Holt den aktuellen Stand der iPad-App von GitHub (Branch ipad-v1) und öffnet ihn in Xcode.
# Aufruf im Terminal:
#   curl -fsSL https://raw.githubusercontent.com/Lina-bit-alt/day-by-day/ipad-v1/ipad/holen.sh | bash
set -euo pipefail

ZIEL="$HOME/Day by Day iPad"
TEAMDATEI="$HOME/.daybyday-ipad-team"
PROJEKT="$ZIEL/DayByDay.xcodeproj/project.pbxproj"
QUELLE="https://codeload.github.com/Lina-bit-alt/day-by-day/tar.gz/refs/heads/ipad-v1"

echo "→ Day by Day fürs iPad wird geholt …"

if ! ls -d /Applications/Xcode*.app >/dev/null 2>&1; then
  echo "✗ Xcode ist nicht installiert. Bitte zuerst Xcode aus dem Mac App Store installieren und einmal öffnen."
  exit 1
fi

# Dein Team (aus Xcode › Signing) merken, damit es bei jedem Update erhalten bleibt.
# Es wird nur auf deinem Mac gespeichert, nie bei GitHub.
if [ -f "$PROJEKT" ]; then
  TEAM=$(sed -nE 's/.*DEVELOPMENT_TEAM = ([A-Z0-9]{10});.*/\1/p' "$PROJEKT" | head -1 || true)
  if [ -n "${TEAM:-}" ]; then echo "$TEAM" > "$TEAMDATEI"; fi
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
curl -fsSL "$QUELLE" -o "$TMP/stand.tar.gz"
tar -xzf "$TMP/stand.tar.gz" -C "$TMP"
NEU=$(find "$TMP" -maxdepth 1 -type d -name 'day-by-day-*' | head -1)
if [ -z "$NEU" ] || [ ! -d "$NEU/ipad/DayByDay.xcodeproj" ]; then
  echo "✗ Der Download war unvollständig. Bitte noch einmal versuchen."
  exit 1
fi

mkdir -p "$ZIEL"
rsync -a --delete --exclude 'xcuserdata/' --exclude 'build/' --exclude '.swiftpm/' "$NEU/ipad/" "$ZIEL/"

TEAM=""
if [ -f "$TEAMDATEI" ]; then
  # Nur eine gültige Team-Kennung (10 Zeichen) übernehmen.
  TEAM=$(grep -E '^[A-Z0-9]{10}$' "$TEAMDATEI" | grep -v '^DEVELOPMEN$' | tail -1 || true)
fi
if [ -n "${TEAM:-}" ]; then
  echo "$TEAM" > "$TEAMDATEI"
  sed -i '' "s/DEVELOPMENT_TEAM = \"\";/DEVELOPMENT_TEAM = ${TEAM};/g" "$PROJEKT"
  echo "✓ Dein Team ist wieder eingetragen."
else
  echo "ℹ︎ Beim ersten Mal wählst du in Xcode einmal dein Team aus (siehe Anleitung, Schritt 4)."
fi

STAND=$(grep -Eo 'MARKETING_VERSION = [0-9.]+' "$PROJEKT" | head -1 | grep -Eo '[0-9.]+$' || echo "?")
echo "✓ Stand $STAND liegt in: $ZIEL"
open "$ZIEL/DayByDay.xcodeproj"
echo "→ Xcode öffnet sich. Dort oben dein iPad wählen und auf ▶ klicken."
