#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
PY="$HOME/Library/Application Support/Day by Day Neustart/AnkiEngine-runtime/venv/bin/python"
if [[ ! -x "$PY" ]]; then echo "Bitte zuerst die passende Day-by-Day-App installieren und anschließend vollständig beenden."; exit 1;fi
echo "Day by Day – sichere Wiederherstellung"
echo "Beende Day by Day vollständig mit Cmd+Q. Der aktuelle Datenordner bleibt als Kopie erhalten."
ZIP="$(osascript -e 'POSIX path of (choose file with prompt "Wähle deine Day-by-Day-Sicherungs-ZIP")')" || exit 0
osascript -e 'display dialog "Die gewählte Sicherung wird zum aktuellen Stand. Neuere Daten bleiben in einem separaten Sicherheitsordner erhalten. Fortfahren?" buttons {"Abbrechen","Wiederherstellen"} default button "Abbrechen" cancel button "Abbrechen" with icon caution' >/dev/null || exit 0
"$PY" "$(dirname "$0")/engine/restore_backup.py" "$ZIP"
echo "Fertig. Öffne Day by Day Neustart und kontrolliere deine Inhalte."
read -r -p "Enter zum Schließen …" _
