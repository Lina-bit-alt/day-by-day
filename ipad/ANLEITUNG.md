# Day by Day aufs iPad bringen

Diese Anleitung brauchst du einmal ausführlich. Danach genügen Schritt 2 und Schritt 7.

**Was du brauchst:** deinen Mac mit Xcode 26, dein iPad, ein USB-C-Kabel und deine Apple-ID (kostenlos reicht).

## 1 · Apple-ID in Xcode eintragen (nur beim ersten Mal)

1. Xcode öffnen.
2. Oben im Menü **Xcode › Settings…** (oder Einstellungen) wählen.
3. Den Reiter **Apple Accounts** öffnen, unten links auf **+** klicken, **Apple Account** wählen und mit deiner Apple-ID anmelden.
4. Fenster schließen.

## 2 · Den aktuellen Stand holen

Das Programm **Terminal** öffnen (Spotlight: ⌘ + Leertaste, „Terminal“ tippen), diese eine Zeile einfügen und Enter drücken:

```
curl -fsSL https://raw.githubusercontent.com/Lina-bit-alt/day-by-day/ipad-v1/ipad/holen.sh | bash
```

Der Ordner **„Day by Day iPad“** landet in deinem Benutzerordner, und Xcode öffnet das Projekt.

## 3 · iPad vorbereiten (nur beim ersten Mal)

1. iPad mit dem Kabel an den Mac anschließen und entsperren.
2. Fragt das iPad „Diesem Computer vertrauen?“, auf **Vertrauen** tippen und den Code eingeben.
3. Auf dem iPad: **Einstellungen › Datenschutz & Sicherheit › Entwicklermodus** einschalten. Das iPad startet neu; danach noch einmal **Einschalten** bestätigen.
   (Der Punkt erscheint manchmal erst, nachdem Xcode das iPad einmal gesehen hat, also nach Schritt 5.)

## 4 · Team auswählen (nur beim ersten Mal)

1. In Xcode links ganz oben auf das blaue Symbol **DayByDay** klicken.
2. In der Mitte unter **Targets** auf **DayByDay**, dann auf den Reiter **Signing & Capabilities**.
3. Bei **Team** dein Team wählen, es heißt **„Dein Name (Personal Team)“**.
4. Der Haken **Automatically manage signing** bleibt an. Die Bundle-ID nicht verändern.

Das Team merkt sich das Holen-Skript ab jetzt selbst.

## 5 · iPad als Ziel wählen

Oben in der Mitte der Xcode-Leiste steht ein Gerätename. Darauf klicken und **dein iPad** auswählen (nicht „Any iOS Device“ und keinen Simulator).

## 6 · Starten

1. Auf **▶** (oben links) klicken. Beim ersten Mal dauert der Bau ein bis zwei Minuten.
2. Fragt der Mac nach dem Schlüsselbund-Passwort, dein Mac-Anmeldepasswort eingeben und **Immer erlauben** wählen.
3. Meldet Xcode, dass die App nicht geöffnet werden darf: Auf dem iPad **Einstellungen › Allgemein › VPN & Geräteverwaltung** öffnen, unter „Entwickler-App“ deine Apple-ID antippen und **Vertrauen** wählen. Dann in Xcode noch einmal ▶.

Die App heißt auf dem iPad **Day by Day**.

## 7 · Aktualisieren

Schritt 2 wiederholen, dann in Xcode ▶. Die neue Version wird **über** die vorhandene installiert.

> **Wichtig:** Die App **nie löschen**, um eine neue Version aufzuspielen. Wer die App löscht, löscht alle Notizen darin. Einfach immer über die vorhandene App installieren.

## Alle 7 Tage neu aufspielen

Mit einer kostenlosen Apple-ID läuft eine selbst aufgespielte App 7 Tage. Danach öffnet sie sich nicht mehr, **die Notizen bleiben aber erhalten**. Dann das iPad anschließen und in Xcode ▶ drücken (ohne die App zu löschen). Mit einem bezahlten Entwicklerkonto (99 € im Jahr) wären es 365 Tage.

## Wenn etwas hakt

| Meldung | Was hilft |
|---|---|
| „No Account for Team“ oder „Signing requires a development team“ | Schritt 1 und 4 |
| „Developer Mode disabled“ | Schritt 3, Punkt 3 |
| „Untrusted Developer“ | Schritt 6, Punkt 3 |
| „Failed to register bundle identifier“ | Xcode einmal schließen und neu öffnen, dann ▶. Bleibt es, mir die Meldung schicken. |
| „iPad is busy: Preparing device…“ | Ein paar Minuten warten, iPad entsperrt lassen. |
| Das iPad erscheint nicht in der Liste | Kabel neu einstecken, iPad entsperren, Schritt 3 Punkt 2. |

Bei jeder anderen Meldung: Bildschirmfoto oder den roten Text kopieren und mir schicken.
