# Day by Day

Dein Uni-Workspace für Planung, Lernen und Prüfungen – lokal auf deinem Mac.

## Installieren (empfohlen)

1. Terminal öffnen: Cmd + Leertaste, „Terminal“ eingeben, Enter.
2. Diese Zeile einfügen und Enter drücken:

   ```
   curl -fsSL https://raw.githubusercontent.com/Lina-bit-alt/day-by-day/main/install.sh | bash
   ```

3. Fertig – Day by Day öffnet sich automatisch und liegt im Ordner „Programme“.

Dieselbe Zeile installiert auch Updates. macOS 12 oder neuer, Apple Silicon und Intel, kostenlos.

## Alternativ: DMG herunterladen

Die DMG gibt es unter **[Releases](../../releases/latest)**. Nach dem Ziehen in „Programme“
einmalig im Terminal ausführen, sonst meldet macOS die App als „beschädigt“:

```
xattr -dr com.apple.quarantine "/Applications/Day by Day.app"
```

Deine Daten bleiben lokal auf deinem Mac. Es ist kein Konto nötig.

## Quellcode

Dieses Repository enthält den vollständigen Quellcode. Mit
`Download-Version-bauen.command` lässt sich die DMG auf einem Mac selbst erstellen
(siehe `START-HIER.txt`).

## Lizenz

Day by Day nutzt die Anki-Bibliothek und steht unter der
GNU Affero General Public License v3.0 (siehe `engine/LICENSE.txt`).
