"""Consistent, private, complete local backup. Called on the engine's serialized HTTP thread."""
from __future__ import annotations
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile

RESTORE = """DAY BY DAY NEUSTART – VOLLSTÄNDIGE LOKALE SICHERUNG
Enthalten sind die originale Anki-Sammlung inklusive Lernverlauf, Medien und
Einstellungen sowie Planer, Module, Dokumente, Prüfungsrunden und lokale
Literaturdaten. Kein API-Schlüssel, keine Apple-Kalenderdaten, keine Inhalte
von Google Docs oder Zotero selbst werden kopiert. Diese bleiben in den
jeweiligen Diensten. Die ZIP enthält persönliche Daten: privat aufbewahren.

WIEDERHERSTELLUNG (ab Day by Day Version 36)
1. Öffne Day by Day → Einstellungen → Datensicherung.
2. Klicke auf „Sicherung wiederherstellen“ und wähle diese ZIP-Datei
   direkt aus. Nicht entpacken.
3. Das Programm prüft die Sicherung. Bestätige erst danach die
   Wiederherstellung. Dein aktueller Datenstand bleibt separat erhalten.
   Day by Day öffnet die wiederhergestellten Daten automatisch.
Bei Bedarf: Menü „Day by Day“ → „Vorherigen Datenstand zurückholen …“.
Falls die App nicht normal startet: Menü „Day by Day“ → „Daten wiederherstellen …“.
Alternativ die mitgelieferte Datei Wiederherstellen-Day-by-Day.command bei
geschlossener App starten. Die bisherige Sammlung wird nicht gelöscht.
"""

def full_backup(engine, planner, docs, exams, folder=None, prefix="Day-by-Day-Sicherung-"):
    if engine.pending is not None or engine.deck is not None:
        raise ValueError("Bitte die Anki-Lernsitzung zuerst pausieren.")
    root = engine.path.resolve()
    folder = Path(folder) if folder is not None else root / "Vollstaendige-Sicherungen"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Der Sicherungsordner ist ungültig.")
    name = prefix + datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f") + ".zip"
    target = folder / name
    # Temp file is private; only publish a complete archive by atomic rename.
    fd, pending_name = tempfile.mkstemp(prefix=".sicherung-", suffix=".tmp", dir=folder)
    os.close(fd)
    pending = Path(pending_name)
    try:
        # The HTTP server is single-threaded. Flush and close Anki while copying.
        # Other local SQLite files are copied using SQLite's snapshot API.
        own = hasattr(engine, "store")  # eigene Lern-Engine: lernstand/ statt collection.anki2
        media = (root / "collection.media").resolve() if own else Path(engine.col.media.dir()).resolve()
        engine.col.close()
        try:
            with tempfile.TemporaryDirectory(prefix="daybyday-snapshot-") as temp:
                temp = Path(temp)
                with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
                    archive.writestr("WIEDERHERSTELLUNG.txt", RESTORE)
                    archive.writestr("Sicherung.json", json.dumps({
                        "format": 1, "app": "Day by Day", "version": "37.0",
                        "created": datetime.now().astimezone().isoformat()
                    }, ensure_ascii=False))
                    for fn, store in (("planer.sqlite3", planner), ("module-dokumente.sqlite3", docs), ("pruefungstraining.sqlite3", exams)):
                        snapshot = temp / fn
                        with sqlite3.connect(snapshot) as copy:
                            store.db.backup(copy)
                        archive.write(snapshot, "AnkiEngine/" + fn)
                    studip_cfg = root / "studip.json"
                    if studip_cfg.is_file() and not studip_cfg.is_symlink():
                        archive.write(studip_cfg, "AnkiEngine/studip.json")
                    home_bg = root / "startseite-hintergrund.jpg"
                    if home_bg.is_file() and not home_bg.is_symlink():
                        archive.write(home_bg, "AnkiEngine/startseite-hintergrund.jpg")
                    collection = root / "collection.anki2"
                    if own:
                        snapshot = temp / "lernstand.sqlite3"
                        source = sqlite3.connect(root / "lernstand" / "lernstand.sqlite3")
                        with sqlite3.connect(snapshot) as copy:
                            source.backup(copy)
                        source.close()
                        archive.write(snapshot, "AnkiEngine/lernstand/lernstand.sqlite3")
                        for extra in (root / "lernstand").glob("*.json"):
                            archive.write(extra, "AnkiEngine/lernstand/" + extra.name)
                        own_media = root / "lernstand" / "medien"
                        for path in (own_media.iterdir() if own_media.is_dir() else []):
                            if path.is_symlink():
                                raise ValueError("Eine Mediendatei ist eine symbolische Verknüpfung.")
                            if path.is_file():
                                archive.write(path, "AnkiEngine/lernstand/medien/" + path.name)
                    if not collection.is_file() and not own:
                        raise ValueError("Die originale Anki-Sammlung fehlt.")
                    # Copy collection + its companion media database (if present).
                    files = [collection] if collection.is_file() else []
                    files.extend(p for p in root.glob("collection.media.db*") if p.is_file())
                    files.extend(p for p in root.glob("collection.anki2-*") if p.is_file())
                    files.extend(p for p in root.glob("imported-apkg-*.json") if p.is_file())
                    for path in files:
                        if path.is_symlink():
                            raise ValueError("Eine Sammlungsdatei ist eine symbolische Verknüpfung.")
                        archive.write(path, "AnkiEngine/" + path.name)
                    if media.is_dir() and (not own or collection.is_file()):
                        if media.parent != root:
                            raise ValueError("Der Anki-Medienordner liegt außerhalb der Sammlung.")
                        for path in media.iterdir():
                            if path.is_symlink():
                                raise ValueError("Eine Mediendatei ist eine symbolische Verknüpfung.")
                            if path.is_file():
                                archive.write(path, "AnkiEngine/" + media.name + "/" + path.name)
        finally:
            engine.col.reopen()
        # Do not publish or prune anything until every ZIP entry has been read
        # and its CRC verified.
        from restore_backup import inspect_archive
        inspect_archive(pending)
        with pending.open("r+b") as stream:
            os.fsync(stream.fileno())
        pending.replace(target)
        return {"filename": name, "path": str(target), "bytes": target.stat().st_size, "verified": True}
    finally:
        pending.unlink(missing_ok=True)
