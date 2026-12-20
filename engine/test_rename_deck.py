"""Test actual Anki 26.11 renaming without changing IDs or learning history."""
from pathlib import Path
import tempfile
from server import Engine, SafeCard
from editor_bridge import NoteEditor

with tempfile.TemporaryDirectory() as tmp:
    engine=Engine(Path(tmp))
    parent=engine.create_deck("Semester::Statistik")["created"]
    child=engine.create_deck("Semester::Statistik::Seminar 1")["created"]
    sub=engine.create_deck("Semester::Statistik::Seminar 1::Kapitel")["created"]
    other=engine.create_deck("Semester::Statistik::Seminar 2")["created"]
    editor=NoteEditor(engine,SafeCard)
    typ=next(t for t in editor.catalog()["types"] if t["kind"]==1 and t["special"]!="mc")
    note=editor.save({"deck_id":sub,"type_id":typ["id"],"fields":{"Front":"Frage","Back":"Antwort"},"tags":"Test"})
    cardid=engine.col.get_note(int(note["note_id"])).card_ids()[0]
    review=engine.start(sub)
    engine.answer(review["token"],4)
    try: engine.rename_deck(child,"Unzulässig während Sitzung")
    except ValueError: pass
    else: raise AssertionError("Rename during active session accepted")
    engine.pause()
    history=engine.history(cardid)
    assert history
    card=engine.col.get_card(cardid)
    before=(card.did, card.due, card.ivl, card.reps, card.lapses)
    result=engine.rename_deck(child,"Seminar A")
    decks={d["id"]:d["name"] for d in result["decks"]}
    assert decks[child]=="Semester::Statistik::Seminar A"
    assert decks[sub]=="Semester::Statistik::Seminar A::Kapitel"
    assert decks[parent]=="Semester::Statistik" and decks[other]=="Semester::Statistik::Seminar 2"
    assert engine.history(cardid)==history
    card=engine.col.get_card(cardid)
    assert (card.did,card.due,card.ivl,card.reps,card.lapses)==before
    for invalid in ("Seminar 2", "seminar 2", "A::B", "", "a\x00b"):
        try: engine.rename_deck(child,invalid)
        except ValueError: pass
        else: raise AssertionError(f"Invalid name allowed: {invalid!r}")
    # Case-only rename is supported by original Anki engine.
    result=engine.rename_deck(child,"seminar A")
    assert {d["id"]:d["name"] for d in result["decks"]}[child]=="Semester::Statistik::seminar A"
    assert {d["id"]:d["name"] for d in result["decks"]}[sub]=="Semester::Statistik::seminar A::Kapitel"
    engine.col.close();engine.lock.close()
print("PASS: real Anki rename of nested deck incl. descendants, retained history, scheduling and IDs; rejects duplicates and active-session rename.")
