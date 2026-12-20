"""Integration with Anki 26.11 using only disposable collections."""
import base64, tempfile
from pathlib import Path
from server import Engine, SafeCard
from editor_bridge import NoteEditor

with tempfile.TemporaryDirectory() as td:
    e=Engine(Path(td)); ed=NoteEditor(e,SafeCard)
    cat=ed.catalog(); did=e.create_deck("Test::Seminar")["created"]
    def payload(kind,fields,**extra):
        typ=next(t for t in cat["types"] if t["special"]==kind or t["kind"]==kind and t["special"]!="mc")
        return {"deck_id":did,"type_id":typ["id"],"fields":fields,"tags":"Uni Klausur::Test",**extra}
    def add(d, count):
        before=e.col.db.scalar("select count(*) from notes")
        p=ed.preview(d); assert p["total"]==count,(p,count)
        assert e.col.db.scalar("select count(*) from notes")==before
        saved=ed.save(d); assert saved["saved"] and saved["cards"]==count,saved
        return e.col.get_note(int(saved["note_id"]))
    upload=ed.upload({"name":"bild.png","data":"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9l2p8AAAAASUVORK5CYII="})
    d=payload(1,{"Front":"<b>Frage</b>","Back":"<ul><li><i>Antwort</i></li></ul><img src=\""+upload["name"]+"\">"})
    note=add(d,1); cid=note.card_ids()[0]
    assert "<ul>" in note["Back"] and upload["name"] in note["Back"] and note.tags==["Uni","Klausur::Test"] or set(note.tags)=={"Uni","Klausur::Test"}
    assert ed.save(d)["saved"] is False
    add(payload(2,{"Front":"Beide Richtungen","Back":"Zwei Karten"}),2)
    add(payload(3,{"Front":"Option aus","Back":"Einfach","Add Reverse":""}),1)
    add(payload(3,{"Front":"Option an","Back":"Zwei Karten","Add Reverse":"x"}),2)
    add(payload(4,{"Front":"Tippen","Back":"Antwort"}),1)
    add(payload(5,{"Text":"{{c1::Alpha}} und {{c2::Beta}} sowie {{c1::Gamma}}","Back Extra":"Hinweis"}),2)
    add(payload("mc",{"Question":"Welche?","Options":"A<br>B<br>C","Correct":"1, 3","Explanation":"Warum"}),1)
    add(payload("io",{"Occlusion":"","Image":"","Header":"Grafik","Back Extra":"Erklärung","Comments":""},io={"name":upload["name"],"mode":"all","masks":[{"shape":"rect","x":10,"y":10,"w":20,"h":10,"group":1},{"shape":"ellipse","x":50,"y":50,"w":20,"h":20,"group":1},{"shape":"polygon","x":30,"y":20,"w":10,"h":10,"group":2,"points":[[0,0],[100,0],[50,100]]}]}),2)
    # New note in dedicated deck, rate it through real scheduler; editing leaves ID and history.
    solo=e.create_deck("Test::Lernverlauf")["created"]
    h=payload(1,{"Front":"Lernverlauf","Back":"Original"});h["deck_id"]=solo
    n=add(h,1); c=e.start(solo); assert c["status"]=="card"
    e.answer(c["token"],4); e.pause()
    old=e.col.get_card(n.card_ids()[0]); hist=e.history(old.id)
    data=ed.read(old.id);data["fields"]["Back"]="<strong>Bearbeitet</strong>"
    assert ed.save(data)["saved"]
    now=e.col.get_card(old.id)
    assert now.id==old.id and now.due==old.due and now.ivl==old.ivl and e.history(now.id)==hist
    assert e.col.get_note(n.id)["Back"]=="<strong>Bearbeitet</strong>"
    # Imported/custom templates remain selectable and unchanged.
    custom=e.col.models.new("Eigene Vorlage")
    for f in ("Prompt","Lösung","Kontext"):e.col.models.add_field(custom,e.col.models.new_field(f))
    template=e.col.models.new_template("Custom card");template["qfmt"]="{{Prompt}}";template["afmt"]="{{FrontSide}}<hr>{{Lösung}}"
    e.col.models.add_template(custom,template);e.col.models.add_dict(custom)
    custom=e.col.models.by_name("Eigene Vorlage")
    assert any(t["id"]==str(custom["id"]) for t in ed.catalog()["types"])
    add({"type_id":str(custom["id"]),"deck_id":did,"fields":{"Prompt":"Eigene Frage","Lösung":"Antwort","Kontext":"Notiz"},"tags":""},1)
    # Unsafe active markup is not persisted by new editor.
    n=add(payload(1,{"Front":"Sicher<script>alert(1)</script>","Back":"<img src=\"https://example.com/image.jpg\" onerror=\"alert(1)\"><b>Okay</b>"}),1)
    assert "script" not in n["Front"] and "https:" not in n["Back"] and "onerror" not in n["Back"]
    e.col.close();e.lock.close()
print("Editor: alle echten Anki-Integrationstests bestanden.")
