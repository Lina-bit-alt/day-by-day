from pathlib import Path
import tempfile,urllib.request,urllib.error,json
from server import Engine, SafeCard
from editor_bridge import NoteEditor
with tempfile.TemporaryDirectory() as tmp:
    e=Engine(Path(tmp)); ed=NoteEditor(e,SafeCard)
    parent=e.create_deck("Alte Stapel::Seminar")["created"]
    child=e.create_deck("Alte Stapel::Seminar::Kapitel")["created"]
    other=e.create_deck("Anderer Stapel")["created"]
    typ=next(t for t in ed.catalog()["types"] if t["name"]=="Basic")
    def add(d,front):
        n=ed.save({"deck_id":d,"type_id":typ["id"],"fields":{"Front":front,"Back":"Antwort"},"tags":""})
        return e.col.get_note(int(n["note_id"])).card_ids()[0]
    cid=add(child,"Frage"); othercid=add(other,"Andere Frage")
    r=e.start(child); assert r["card"]["id"]==str(cid)
    original=e.col.get_card(cid);before=(original.due,original.ivl,original.reps,original.lapses)
    d=ed.read(cid); d.update(review_token=r["token"],fields={"Front":"Korrigierte Frage","Back":"<ul><li>Neue Antwort</li></ul>"})
    assert ed.review_preview(d)["total"]==1
    result=ed.review_save(d); assert result["saved"],result
    rr=result["review"]; assert rr["status"]=="card" and rr["card"]["id"]==str(cid) and rr["answers"]==0 and rr["token"]!=r["token"]
    assert "Korrigierte Frage" in rr["card"]["question"] and "Neue Antwort" in rr["card"]["answer"]
    card=e.col.get_card(cid); assert (card.due,card.ivl,card.reps,card.lapses)==before
    assert len(e.history(cid)["rows"])==0
    try:e.answer(r["token"],4)
    except ValueError:pass
    else:raise AssertionError("old token accepted")
    e.answer(rr["token"],4);e.pause()
    history=e.history(cid)
    moved=e.rename_deck(parent,"Seminar A","Semester::Statistik::Seminar 1")
    names={x["id"]:x["name"] for x in moved["decks"]}
    assert names[child]=="Semester::Statistik::Seminar 1::Seminar A::Kapitel" and names[parent]=="Semester::Statistik::Seminar 1::Seminar A",names
    assert e.history(cid)==history
    try:e.delete_deck(parent,False)
    except ValueError:pass
    else:raise AssertionError("unconfirmed deletion")
    result=e.delete_deck(parent,True)
    assert set(result["deleted"])=={parent,child},result
    assert e.col.get_card(othercid).id==othercid
    assert not e.col.db.scalar("select count() from cards where id=?",cid)
    assert list((Path(tmp)/"backups").iterdir())
    e.col.close();e.lock.close()
print("PASS: actual Anki review correction, scheduling, token and count, nested move, backup and deliberate deletion.")
