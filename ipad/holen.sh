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

if ! command -v xcodebuild >/dev/null 2>&1 || [ ! -d "/Applications/Xcode.app" ]; then
  echo "✗ Xcode ist nicht installiert. Bitte zuerst Xcode aus dem Mac App Store installieren und einmal öffnen."
  exit 1
fi

# Dein Team (aus Xcode › Signing) merken, damit es bei jedem Update erhalten bleibt.
# Es wird nur auf deinem Mac gespeichert, nie bei GitHub.
if [ -f "$PROJEKT" ]; then
  TEAM=$(grep -Eo 'DEVELOPMENT_TEAM = [A-Z0-9]{10};' "$PROJEKT" | head -1 | grep -Eo '[A-Z0-9]{10}' || true)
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
rsync -a --delete --exclude 'xcuserdata/' --exclude 'build/' "$NEU/ipad/" "$ZIEL/"

if [ -f "$TEAMDATEI" ]; then
  TEAM=$(cat "$TEAMDATEI")
  sed -i '' "s/DEVELOPMENT_TEAM = \"\";/DEVELOPMENT_TEAM = $TEAM;/g" "$PROJEKT"
  echo "✓ Dein Team ist wieder eingetragen."
else
  echo "ℹ︎ Beim ersten Mal wählst du in Xcode einmal dein Team aus (siehe Anleitung, Schritt 4)."
fi

STAND=$(grep -Eo 'MARKETING_VERSION = [0-9.]+' "$PROJEKT" | head -1 | grep -Eo '[0-9.]+$' || echo "?")
echo "✓ Stand $STAND liegt in: $ZIEL"
open "$ZIEL/DayByDay.xcodeproj"
echo "→ Xcode öffnet sich. Dort oben dein iPad wählen und auf ▶ klicken."
