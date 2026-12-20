"""Full local backup + recovery with actual Anki 26.11 and disposable SQLite stores."""
import base64, json, tempfile, zipfile, sqlite3
from pathlib import Path
from server import Engine, SafeCard
from editor_bridge import NoteEditor
from documents_store import DocumentsStore
from planner_store import PlannerStore
from exams import ExamStore
from backup_bundle import full_backup

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)/"source"
    engine = Engine(root)
    planner = PlannerStore(root/"planer.sqlite3")
    docs = DocumentsStore(root/"module-dokumente.sqlite3")
    exams = ExamStore(root/"pruefungstraining.sqlite3",docs)
    tree = {"folders":[{"id":"f","name":"5. Semester","parent":"","color":"hex-a24f83"}],"modules":[{"id":"m","name":"Statistik","folder":"f","color":"rose","notes":"Meine gespeicherte Notiz","courses":[{"id":"c","name":"Seminar","kind":"Seminar","notes":"Seminarnotiz"}]}]}
    docs.save(tree,0)
    did=docs.upload({"module_id":"m","course_id":"c","filename":"Skript.txt","category":"Skripte"},b"Testdokument")["id"]
    payload=dict(schema=1,**{k:[] for k in ("tasks","deadlines","sessions","plans","slots","questions","notes","absences")},thesis={"question":"Forschungsfrage"},focus="Lernen",palette="rose",font="baskerville",weekStart="2026-12-14")
    payload["tasks"]=[{"id":"t","title":"Aufgabe","date":"2026-12-20","repeat":False,"done":True}]
    planner.save(payload,0)
    cfg={"document_ids":[did],"mode":"mc","style":"practice","count":5,"method":"import"}
    questions=[dict(question="Frage "+str(i),options=["A","B","C","D"],correct=[0],expected="A",explanation="E",source_id=did,location="1",evidence="Test") for i in range(5)]
    result=exams.create({**cfg,"package":json.dumps({"questions":questions})})
    sid=result["id"]
    exams.answer({"id":sid,"index":0,"answer":[0]})
    ed=NoteEditor(engine,SafeCard)
    deck=engine.create_deck("Seminar::Test")["created"]
    typ=next(t for t in ed.catalog()["types"] if t["special"]==1 or (t["kind"]==1 and t["special"]!="mc"))
    img=ed.upload({"name":"bild.png","data":"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9l2p8AAAAASUVORK5CYII="})
    note=ed.save({"deck_id":deck,"type_id":typ["id"],"fields":{"Front":"Frage","Back":'<img src="'+img["name"]+'">'},"tags":"Test"})
    cardid=engine.col.get_note(int(note["note_id"])).card_ids()[0]
    review=engine.start(deck)
    try:full_backup(engine,planner,docs,exams)
    except ValueError as exc:assert "pausieren" in str(exc)
    else:raise AssertionError("Backup during active review must not be allowed")
    engine.answer(review["token"],4);engine.pause()
    history=engine.history(cardid)
    assert history["rows"] if isinstance(history,dict) else history
    archive=full_backup(engine,planner,docs,exams)
    assert Path(archive["path"]).is_file() and archive["bytes"]>0
    assert engine.history(cardid)==history # source collection reopened and usable
    assert docs.read(did)[2]==b"Testdokument"
    restored=Path(tmp)/"restored"
    with zipfile.ZipFile(archive["path"]) as z:
        assert z.testzip() is None
        assert {"AnkiEngine/collection.anki2","AnkiEngine/planer.sqlite3","AnkiEngine/module-dokumente.sqlite3","AnkiEngine/pruefungstraining.sqlite3","WIEDERHERSTELLUNG.txt"}<=set(z.namelist())
        assert not any("api_key" in name.lower() or "sicherung-" in name.lower() for name in z.namelist())
        z.extractall(restored)
    copied=restored/"AnkiEngine"
    e2=Engine(copied)
    p2=PlannerStore(copied/"planer.sqlite3")
    d2=DocumentsStore(copied/"module-dokumente.sqlite3")
    x2=ExamStore(copied/"pruefungstraining.sqlite3",d2)
    assert e2.history(cardid)==history
    assert e2.col.get_card(cardid).note()["Front"]=="Frage"
    assert (Path(e2.col.media.dir())/img["name"]).read_bytes()==(Path(engine.col.media.dir())/img["name"]).read_bytes()
    assert p2.get()["planner"]==payload
    assert d2.get()["tree"]==tree and d2.read(did)[2]==b"Testdokument"
    assert x2.public(x2.get(sid))["index"]==1
    x2.close();d2.close();p2.close();e2.col.close();e2.lock.close()
    exams.close();docs.close();planner.close();engine.col.close();engine.lock.close()
print("PASS: vollständige lokale Sicherung und Wiederherstellung, Anki-Historie, Medien, Dateien, Planer, Modulnotizen, Prüfungsfortschritt; keine aktiven Lernkarten unterbrochen.")
