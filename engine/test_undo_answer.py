"""Zur vorherigen Karte zurückgehen (Ankis Rückgängig) – echte Anki-Sammlung."""
import tempfile
from pathlib import Path
from server import Engine, SafeCard
from editor_bridge import NoteEditor

with tempfile.TemporaryDirectory() as t:
    e=Engine(Path(t));d=e.create_deck("X")["created"]
    ed=NoteEditor(e,SafeCard);typ=next(x for x in ed.catalog()["types"] if x["kind"]==1 and x["special"]!="mc")
    for i in range(3):ed.save({"deck_id":d,"type_id":typ["id"],"fields":{"Front":f"F{i}","Back":"B"},"tags":""})
    r=e.start(d)
    try:e.undo_answer()
    except ValueError:pass
    else:raise AssertionError("ohne Bewertung darf nichts zurückgenommen werden")
    first=r["card"]["id"];reps=e.col.get_card(int(first)).reps
    r2=e.answer(r["token"],3);assert r2["answers"]==1
    u=e.undo_answer()
    assert u["status"]=="card" and u["card"]["id"]==first and u.get("undone") and u["answers"]==0, u
    assert e.col.get_card(int(first)).reps==reps, "Bewertung wirklich zurückgenommen"
    r3=e.answer(u["token"],4);assert r3["answers"]==1 and e.col.get_card(int(first)).reps==reps+1
    e.pause();e.col.close()
print("PASS: letzte Bewertung zurückgenommen, gleiche Karte erneut gezeigt und neu bewertet.")
