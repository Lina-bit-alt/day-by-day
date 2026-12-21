# Eigene Lern-Engine (ab Version 38)

Day by Day lernt ab Version 38 nicht mehr mit der Anki-Bibliothek, sondern mit
einer eigenen Engine. Die Regeln (FSRS 6, Lernschritte, Streuung, Mindestabstände,
Kartendarstellung, Eingabevergleich, Beschriftungen) sind aus Ankis Quellcode
nachgebaut und werden mit der echten Anki-Engine verglichen.

| Teil | Datei |
|---|---|
| Planung (Mac) | `engine/lernkern.py` |
| Kartendarstellung | `engine/lernrender.py` |
| Engine mit derselben Schnittstelle wie bisher | `engine/lernengine.py` |
| Notizeditor, Textimport | `engine/lerneditor.py` |
| Übernahme, .apkg-Import/-Export, FSRS-Optimierung | `engine/anki_bruecke.py`, `engine/export_anki.py` |
| Planung (iPad, JavaScript) | `lernengine/ipad-kern/core.js` |

Die Anki-Bibliothek bleibt im Mac-Paket nur noch als Umwandler für Anki-Dateien
(.apkg) und als Rechenwerk für die FSRS-Optimierung.

## Erster Start
Liegt im Datenordner eine Anki-Sammlung und noch keine eigene Datenbank, wird
die Sammlung einmal übernommen: vorher Sicherheitskopie in `backups/vor-uebernahme-…`,
Übernahme aus einer Kopie, Nachzählen (Karten, Notizen, Verlauf, Medien), erst
dann wird `lernstand/` aktiv. Die Anki-Datei selbst wird nie verändert. Danach
zeigt die App einmal den Prüfbericht.

## Notfall: zurück zur Anki-Sammlung
Datei `lernstand/ANKI-MODUS` im Datenordner anlegen und die App neu starten.
Dann lernt die App wieder mit der unveränderten Anki-Sammlung (Bewertungen aus
der eigenen Engine sind dort nicht enthalten; sie lassen sich vorher über
„Stapel exportieren“ als .apkg mitnehmen).

## Prüfungen (`lernengine/pruefungen`)
Brauchen Python mit `anki==26.11` und Node. `simulate.py` erzeugt Sammlungen mit
echtem Lernverlauf, die übrigen Skripte vergleichen Zustände, Antworten,
Darstellung, Beschriftungen, Übernahme und alle Funktionen mit Anki.
