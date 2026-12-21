"""V38: Bildverdeckung mit Anki-Zusatzangaben bearbeiten (auch während des Lernens), Karten beim Lernen überspringen/aussetzen samt Rückgängig."""
import base64, io as _io, sys, tempfile, zlib, struct
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from server import open_engine
from lerneditor import add_simple_note

def png(w=40, h=30):
    raw = b"".join(b"\x00" + b"\xff\xee\xdd" * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

ok = []
def check(cond, label):
    assert cond, label
    ok.append(label)

with tempfile.TemporaryDirectory() as t:
    e, ed = open_engine(Path(t))
    did = int(e.create_deck("Test")["created"])
    img = {"name": "bild.png", "data": base64.b64encode(png()).decode()}
    add_simple_note(e, {"deck_id": did, "type": "occlusion", "image": img, "question": "Kopf", "answer": "Fuß",
                        "masks": [{"x": 10, "y": 10, "w": 20, "h": 20, "shape": "rect"}, {"x": 50, "y": 50, "w": 20, "h": 20, "shape": "rect"}]})
    nid = e.store.db.execute("select id from notes").fetchone()[0]
    n = e.note(nid)
    # Wie von Anki geschrieben: Drehung, Farbe, Textbeschriftung (c0) mit maskiertem Doppelpunkt
    occl = ("{{c1::image-occlusion:rect:left=.1:top=.1:width=.2:height=.2:angle=625:fill=#ff0000}}<br>"
            "{{c2::image-occlusion:ellipse:left=.5:top=.5:rx=.1:ry=.1}}<br>"
            "{{c0::image-occlusion:text:left=.3:top=.8:text=Hinweis\\: Herz:scale=1.2:fs=.05}}<br>")
    fields = dict(n["fields"]); fields["Occlusion"] = occl
    e.store.db.execute("begin"); e._write_note_fields(nid, n["model"], fields, n["tags"]); e.store.db.execute("commit")
    cards = {r[1]: r[0] for r in e.store.db.execute("select id, ord from cards where note_id=?", (nid,))}
    check(sorted(cards) == [0, 1], "zwei Karten aus zwei Gruppen")
    # Lernstand der ersten Karte setzen, um Erhalt zu prüfen
    e.store.db.execute("update cards set type=2, queue=2, ivl=17, due=0 where id=?", (cards[0],))

    read = ed.read(cards[0])
    payload = lambda masks, keep, tok="": {"type_id": read["type_id"], "deck_id": read["deck_id"], "card_id": str(cards[0]), "review_token": tok,
                                          "fields": read["fields"], "tags": read["tags"], "io": {"name": "bild.png", "mode": "one", "masks": masks, "keep": keep}}
    keep = ["{{c0::image-occlusion:text:left=.3:top=.8:text=Hinweis\\: Herz:scale=1.2:fs=.05}}"]
    masks = [{"x": 12, "y": 10, "w": 20, "h": 20, "shape": "rect", "group": 1, "extra": {"angle": "625", "fill": "#ff0000"}},
             {"x": 50, "y": 50, "w": 20, "h": 20, "shape": "ellipse", "group": 2}]
    r = ed.save(payload(masks, keep))
    check(r["saved"], "außerhalb des Lernens gespeichert")
    occ = e.note(nid)["fields"]["Occlusion"]
    check(":angle=625" in occ and ":fill=#ff0000" in occ, "Drehung und Farbe bleiben erhalten")
    check("text=Hinweis\\: Herz" in occ, "Textbeschriftung bleibt unverändert")
    check("left=0.120000" in occ, "verschobene Fläche gespeichert")
    c0 = e.card(cards[0]); check(c0["ivl"] == 17 and c0["type"] == 2, "Lernstand der Karte erhalten")

    # Ungültige Zusatzangaben werden abgelehnt
    for bad in ({"angle": "1}}<script>"}, {"left": "0.5"}):
        try:
            ed.save(payload([{**masks[0], "extra": bad}, masks[1]], keep)); check(False, "x")
        except ValueError:
            pass
    try:
        ed.save(payload(masks, ["<img src=x onerror=alert(1)>"])); check(False, "x")
    except ValueError:
        pass
    check(True, "ungültige Angaben abgelehnt")

    # Während des Lernens: Masken ändern und neue Gruppe hinzufügen
    s = e.start(did)
    check(s["status"] == "card", "Lernrunde läuft")
    cur = s["card"]["id"]
    read = ed.read(cur); cards_now = {r[1]: r[0] for r in e.store.db.execute("select id, ord from cards where note_id=?", (nid,))}
    pay = {"type_id": read["type_id"], "deck_id": read["deck_id"], "card_id": cur, "review_token": s["token"], "fields": read["fields"], "tags": read["tags"],
           "io": {"name": "bild.png", "mode": "one", "masks": masks + [{"x": 5, "y": 60, "w": 10, "h": 10, "shape": "rect", "group": 3}], "keep": keep}}
    r = ed.review_save(pay)
    check(r["saved"] and r["review"]["status"] == "card", "Masken während des Lernens geändert")
    check(e.store.db.execute("select count(*) from cards where note_id=?", (nid,)).fetchone()[0] == 3, "neue Gruppe ergibt neue Karte")
    check(str(r["review"]["card"]["id"]) == str(cur), "dieselbe Karte wird weiter gezeigt")
    try:
        ed.review_save({**pay, "review_token": r["review"]["token"], "io": {**pay["io"], "name": "anderes.png"}}); check(False, "x")
    except ValueError:
        check(True, "neues Bild während des Lernens abgelehnt")

    # Überspringen, Aussetzen, Rückgängig
    e.pause()
    add_simple_note(e, {"deck_id": did, "type": "basic", "question": "A?", "answer": "a"})
    add_simple_note(e, {"deck_id": did, "type": "basic", "question": "B?", "answer": "b"})
    s = e.start(did); first = s["card"]["id"]; total = sum(s["counts"].values())
    r = e.review_hold(s["token"], "bury")
    check(r["status"] == "card" and r["card"]["id"] != first and r["can_undo"], "überspringen zeigt nächste Karte")
    check(e.card(first)["queue"] == -3, "übersprungene Karte bis morgen zurückgestellt")
    u = e.undo_answer()
    check(u.get("undone") and u["card"]["id"] == first and e.card(first)["queue"] >= 0, "Überspringen rückgängig")
    check(u["answers"] == 0, "Antwortzahl unverändert")
    r = e.review_hold(u["token"], "suspend")
    check(e.card(first)["queue"] == -1, "Karte ausgesetzt")
    check(sum(r["counts"].values()) == total - 1, "Zähler ohne ausgesetzte Karte")
    u = e.undo_answer(); check(u["card"]["id"] == first, "Aussetzen rückgängig")
    sib = e.card(first)["note_id"]
    r = e.review_hold(u["token"], "suspend_note")
    check(all(x[0] == -1 for x in e.store.db.execute("select queue from cards where note_id=?", (sib,))), "Notiz ausgesetzt")
    try:
        e.review_hold(r["token"], "loeschen"); check(False, "x")
    except ValueError:
        check(True, "unbekannte Aktion abgelehnt")
    try:
        e.review_hold("falsch", "bury"); check(False, "x")
    except ValueError:
        check(True, "veraltete Karte abgelehnt")
    # Tageswechsel stellt Zurückgestellte wieder her
    s2 = r; e.review_hold(s2["token"], "bury") if s2["status"] == "card" else None
    e.pause(); e.store.set_meta("unburied_day", -1); e.start(did)
    check(e.store.db.execute("select count(*) from cards where queue=-3").fetchone()[0] == 0, "Zurückgestellte kommen am nächsten Tag wieder")
    # Hinzufügen während der Lernrunde (wie Ankis „Hinzufügen“), Bearbeiten bleibt geschützt
    e.pause(); s = e.start(did)
    if s["status"] == "card":
        cat = ed.catalog(); basic = next(t for t in cat["types"] if t.get("special") == "standard")
        names = [f["name"] for f in basic["fields"]]
        before_tok = s["token"]
        r = ed.save({"type_id": basic["id"], "deck_id": str(did), "fields": {names[0]: "Neu beim Lernen", names[1]: "ja"}, "tags": ""})
        check(r["saved"] and e.pending and e.pending[0] == before_tok, "Notiz während der Lernrunde hinzugefügt, Karte bleibt aktiv")
        try:
            ed.save({"type_id": basic["id"], "deck_id": str(did), "card_id": s["card"]["id"], "fields": {names[0]: "x", names[1]: "y"}, "tags": ""}); check(False, "x")
        except ValueError:
            check(True, "Bearbeiten bestehender Karten während der Lernrunde weiter gesperrt")
        r = e.answer(before_tok, 3)
        check(isinstance(r, dict) and "status" in r and e.answers >= 1, "Bewerten danach möglich")
    e.close()
print("PASS V38: " + ", ".join(ok))
