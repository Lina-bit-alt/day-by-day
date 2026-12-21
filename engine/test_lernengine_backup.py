"""Eigene Lern-Engine: Übernahme beim Start, vollständige Sicherung und Wiederherstellung."""
import shutil, sqlite3, tempfile, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from server import open_engine, home_bg_save, home_bg_get, home_bg_remove, home_bg_library, home_bg_preset
from planner_store import PlannerStore
from documents_store import DocumentsStore
from exams import ExamStore
from backup_bundle import full_backup
from restore_backup import inspect_archive, restore
src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/le/sim21")
td = Path(tempfile.mkdtemp()); data = td / "AnkiEngine"
shutil.copytree(src, data)
before = (data / "collection.anki2").read_bytes()
engine, editor = open_engine(data)
assert (data / "collection.anki2").read_bytes() == before, "Anki-Datei verändert"
assert hasattr(engine, "store"), "eigene Engine nicht aktiv"
dl = engine.deck_list(); assert "migration_report" in dl and all(dl["migration_report"]["geprueft"].values()), dl.get("migration_report")
assert "migration_report" not in engine.deck_list(), "Bericht soll nur einmal kommen"
n_cards = engine.store.db.execute("select count() from cards").fetchone()[0]
# eine Antwort, damit sich der Stand von der Anki-Datei unterscheidet
did = int(next(d["id"] for d in dl["decks"] if d["review"] or d["new"]))
r = engine.start(did); engine.answer(r["token"], 3); engine.pause()
n_rev = engine.store.db.execute("select count() from revlog").fetchone()[0]
docs = DocumentsStore(data / "module-dokumente.sqlite3"); exams = ExamStore(data / "pruefungstraining.sqlite3", docs); planner = PlannerStore(data / "planer.sqlite3")
# Hintergrundbild der Übersicht: eigene Datei, wird mitgesichert
jpeg = b"\xff\xd8\xff\xe0" + b"0" * 400 + b"\xff\xd9"
try: home_bg_save(data, b"<svg/>"); raise AssertionError("kein Bild angenommen")
except ValueError: pass
assert len(home_bg_library()["items"]) == 11, "Bildbibliothek unvollständig"
try: home_bg_preset(data, "../planer"); raise AssertionError("unbekannter Name angenommen")
except ValueError: pass
home_bg_preset(data, "wald"); assert (data / "startseite-hintergrund.jpg").stat().st_size > 100000
home_bg_save(data, jpeg); assert home_bg_get(data)["image"].startswith("data:image/jpeg;base64,")
res = full_backup(engine, planner, docs, exams, folder=td / "sich")
info = inspect_archive(res["path"])
engine.close(); planner.close(); exams.close(); docs.close(); engine.lock.close()
target = td / "wieder" / "AnkiEngine"
restore(res["path"], target)
db = sqlite3.connect(target / "lernstand" / "lernstand.sqlite3")
assert db.execute("select count() from cards").fetchone()[0] == n_cards
assert db.execute("select count() from revlog").fetchone()[0] == n_rev
assert (target / "startseite-hintergrund.jpg").read_bytes() == jpeg, "Hintergrundbild fehlt"
home_bg_remove(target); assert home_bg_get(target)["image"] == ""
assert (target / "collection.anki2").exists(), "alte Anki-Datei fehlt in der Sicherung"
e2, _ = open_engine(target)
assert e2.deck_list()["decks"], "wiederhergestellte Engine startet nicht"
print("PASS Lern-Engine: Übernahme, Sicherung, Wiederherstellung", info["files"], "Dateien")
