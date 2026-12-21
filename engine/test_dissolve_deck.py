"""Stapel auflösen und gleichnamige Stapel zusammenführen – echte Anki-Sammlung."""
from pathlib import Path
import tempfile
from server import Engine, SafeCard
from editor_bridge import NoteEditor

with tempfile.TemporaryDirectory() as tmp:
    e=Engine(Path(tmp))
    for n in ["WPF","WPF::Seminar ALM","WPF::Seminar ALM::Seminar ALM","WPF::Seminar ALM::Seminar ALM::S1","WPF::Seminar ALM::Seminar ALM::S2","WPF::Seminar ALM::Extra","Top","Top::A","A"]:
        e.create_deck(n)
    ids={d.name:int(d.id) for d in e.col.decks.all_names_and_ids()}
    ed=NoteEditor(e,SafeCard);typ=next(t for t in ed.catalog()["types"] if t["kind"]==1 and t["special"]!="mc")
    def add(deck,txt):
        n=ed.save({"deck_id":ids[deck],"type_id":typ["id"],"fields":{"Front":txt,"Back":"x"},"tags":""});return e.col.get_note(int(n["note_id"])).card_ids()[0]
    c1=add("WPF::Seminar ALM::Seminar ALM::S1","s1");c2=add("WPF::Seminar ALM::Seminar ALM::S2","s2")
    own=add("WPF::Seminar ALM","eigene Karte des Überstapels");ex=add("WPF::Seminar ALM::Extra","extra")
    ta=add("Top::A","top a");a=add("A","a")
    r=e.start(ids["WPF::Seminar ALM::Seminar ALM::S1"]);r=e.answer(r["token"],3);e.pause()
    reps=e.col.get_card(c1).reps
    # Ohne Unterstapel / ohne Bestätigung abgelehnt
    for bad in ((ids["A"],True),(ids["WPF::Seminar ALM"],False)):
        try:e.dissolve_deck(*bad)
        except ValueError:pass
        else:raise AssertionError(bad)
    res=e.dissolve_deck(ids["WPF::Seminar ALM"],True)
    names={d.name:int(d.id) for d in e.col.decks.all_names_and_ids()}
    assert "WPF::Seminar ALM::Seminar ALM" not in names, names
    assert names["WPF::Seminar ALM"]==ids["WPF::Seminar ALM::Seminar ALM"], "Innerer Stapel behält seine ID"
    assert names["WPF::Seminar ALM::S1"]==ids["WPF::Seminar ALM::Seminar ALM::S1"]
    assert names["WPF::Extra"]==ids["WPF::Seminar ALM::Extra"]
    assert e.col.get_card(c1).did==names["WPF::Seminar ALM::S1"] and e.col.get_card(c1).reps==reps, "Lernstand bleibt"
    assert e.col.get_card(own).did==names["WPF"], "Eigene Karten wandern in den übergeordneten Stapel"
    assert not any("__aufloesen" in n for n in names)
    print(res["message"])
    # Oberstapel auf oberster Ebene auflösen, Konflikt mit vorhandenem Stapel "A" -> zusammenführen
    res=e.dissolve_deck(ids["Top"],True)
    names={d.name:int(d.id) for d in e.col.decks.all_names_and_ids()}
    assert "Top" not in names and "Top::A" not in names, names
    assert e.col.get_card(ta).did==names["A"] and e.col.get_card(a).did==names["A"]
    print(res["message"])
    # Zuordnung: gleichnamigen Stapel mit vorhandenem Veranstaltungsstapel zusammenführen
    e.create_deck("Import");e.create_deck("Import::Kap1")
    ids2={d.name:int(d.id) for d in e.col.decks.all_names_and_ids()}
    k=add.__wrapped__ if hasattr(add,"__wrapped__") else None
    n=ed.save({"deck_id":ids2["Import::Kap1"],"type_id":typ["id"],"fields":{"Front":"imp","Back":"x"},"tags":""});ic=e.col.get_note(int(n["note_id"])).card_ids()[0]
    try:e.rename_deck(ids2["Import"],"Seminar ALM","WPF")
    except ValueError:pass
    else:raise AssertionError("ohne merge muss Konflikt gemeldet werden")
    res=e.rename_deck(ids2["Import"],"Seminar ALM","WPF",True)
    names={d.name:int(d.id) for d in e.col.decks.all_names_and_ids()}
    assert "Import" not in names and e.col.get_card(ic).did==names["WPF::Seminar ALM::Kap1"], names
    print(res["message"])
    e.col.close()
print("PASS: Auflösen, Konflikt-Zusammenführung und Zuordnung ohne Doppelstapel.")
