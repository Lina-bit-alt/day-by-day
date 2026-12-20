"""Lernfortschritt eines Stapels (inkl. Unterstapel) zurücksetzen – echte Anki-Sammlung."""
from pathlib import Path
import tempfile
from server import Engine, SafeCard
from editor_bridge import NoteEditor

with tempfile.TemporaryDirectory() as tmp:
    engine=Engine(Path(tmp))
    parent=engine.create_deck("Psychologie")["created"]
    child=engine.create_deck("Psychologie::Kapitel 1")["created"]
    other=engine.create_deck("Statistik")["created"]
    editor=NoteEditor(engine,SafeCard)
    typ=next(t for t in editor.catalog()["types"] if t["kind"]==1 and t["special"]!="mc")
    ids={}
    for did,label in ((parent,"p"),(child,"c"),(other,"o")):
        note=editor.save({"deck_id":did,"type_id":typ["id"],"fields":{"Front":"Frage "+label,"Back":"Antwort"},"tags":""})
        ids[label]=engine.col.get_note(int(note["note_id"])).card_ids()[0]
    # Alle drei Karten lernen
    for did in (parent,other):
        r=engine.start(did)
        while r.get("status")=="card":
            r=engine.answer(r["token"],4)
        engine.pause()
    for k in ids: assert engine.col.get_card(ids[k]).type!=0, k
    history=engine.history(ids["c"])
    # Während einer Sitzung abgelehnt
    engine.start(other)
    try: engine.reset_deck(parent,True)
    except ValueError: pass
    else: raise AssertionError("Reset während Sitzung erlaubt")
    engine.pause()
    # Ohne Bestätigung abgelehnt
    try: engine.reset_deck(parent,False)
    except ValueError: pass
    else: raise AssertionError("Reset ohne Bestätigung erlaubt")
    result=engine.reset_deck(parent,True)
    assert result["reset"]==2, result
    for k in ("p","c"):
        c=engine.col.get_card(ids[k]); assert c.type==0 and c.queue==0 and c.reps==0 and c.lapses==0, (k,c.type,c.reps)
    assert engine.col.get_card(ids["o"]).type!=0, "Anderer Stapel darf nicht zurückgesetzt werden"
    after=engine.history(ids["c"])["rows"]
    assert all(r in after for r in history["rows"]), "Bewertungsverlauf bleibt erhalten"
    assert after[0]["type"]==4, "Zurücksetzen ist im Verlauf vermerkt"
    assert any((Path(tmp)/"backups").iterdir()), "Sicherung wurde erstellt"
    counts={d["id"]:d for d in result["decks"]}
    assert counts[parent]["new"]>=1
    engine.col.close()
print("PASS: Lernfortschritt inkl. Unterstapel zurückgesetzt, anderer Stapel unverändert, Verlauf erhalten, Sicherung erstellt.")
