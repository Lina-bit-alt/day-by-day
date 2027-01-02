# Day by Day für das iPad

Eigenständige iPad-App „Notizen“ (Branch `ipad-v1`). Die Mac-App bleibt davon unberührt.

- `App/` – App-Hülle: Start, Navigation, Einstellungen
- `Versuchsstand/` – Prüfungen der technischen Risiken (wird vor Etappe 1 wieder entfernt)
- `Packages/NotesCore/` – Datenmodell und Speicher, ohne Oberfläche, mit Tests
- `Packages/DayByDayUI/` – `DesignSystem` (Farben, Schriften, Knöpfe) und `NotesUI` (Schreibfläche, Werkzeuge)
- `Config/Info.plist` – Notizen in der Dateien-App sichtbar
- `holen.sh` – holt den aktuellen Stand auf den Mac und öffnet ihn in Xcode
- `ANLEITUNG.md` – Installation aufs iPad, Schritt für Schritt

Bundle-ID: `de.daybyday.lina.ipad` (nie ändern). Im Repository steht kein Team und keine persönliche Datei.
Bau-Check: `.github/workflows/ipad.yml`, Ergebnis auf Branch `ipad-ci-log`.
