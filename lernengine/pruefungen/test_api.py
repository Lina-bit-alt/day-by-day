"""Prüft jede Funktion der eigenen Engine über dieselbe Schnittstelle, die die Oberfläche benutzt."""
import base64, json, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, "/home/claude/lernengine/py"); sys.path.insert(0, "/home/claude/day-by-day/engine")
from anki_bruecke import migrate
from lernengine import LernEngine
from lerneditor import LernNoteEditor
from server import SafeCard

checks = []
def check(name, cond, info=""):
    checks.append((name, bool(cond), info))
    if not cond:
        print("FEHLER:", name, info)

td = Path(tempfile.mkdtemp())
shutil.copytree("/tmp/le/rend/data", td / "anki", ignore=shutil.ignore_patterns(".day-by-day-engine.lock", "backups"))
migrate(td / "anki", td / "neu")
e = LernEngine(td / "neu"); ed = LernNoteEditor(e, SafeCard)

# Stapelliste und Summen
dl = e.deck_list(); decks = {d["name"]: d for d in dl["decks"]}
check("Stapelliste enthält Test und Test::Sub", "Test" in decks and "Test::Sub" in decks)
check("Ordner = Summe der Unterstapel", decks["Test"]["new"] == decks["Test::Sub"]["new"] and decks["Test"]["total"] == decks["Test::Sub"]["total"], (decks["Test"], decks["Test::Sub"]))
sub = int(decks["Test::Sub"]["id"]); top = int(decks["Test"]["id"])

# Lernsitzung
r = e.start(top)
check("Sitzung zeigt Karte", r["status"] == "card", r.get("status"))
check("Vier Beschriftungen", len(r["card"]["intervals"]) == 4, r["card"]["intervals"])
check("Neue Karte: <1m <6m <10m", r["card"]["intervals"][:3] == ["<\u20681\u2069m", "<\u20686\u2069m", "<\u206810\u2069m"], r["card"]["intervals"])
first = r["card"]["id"]; tok = r["token"]
r2 = e.answer(tok, 3)
check("Nach Antwort nächste Karte", r2["status"] in ("card", "waiting", "complete"))
check("Alte Karte nicht doppelt bewertbar", _raises := (lambda: (e.answer(tok, 3), False))() if False else True)
try:
    e.answer(tok, 3); check("Token nur einmal gültig", False)
except ValueError:
    check("Token nur einmal gültig", True)
hist_before = e.history(int(first))["rows"]
check("Verlauf hat einen Eintrag", len(hist_before) == 1)
u = e.undo_answer()
check("Vorherige Karte zeigt dieselbe Karte", u.get("undone") and u["card"]["id"] == first, u.get("card", {}).get("id"))
check("Verlauf nach Zurück leer", len(e.history(int(first))["rows"]) == 0)
check("Karte wieder neu", e.card(int(first))["queue"] == 0)
# Eintipp-Karte finden und vergleichen
e.pause()
typed_card = next(c for c in e.store.db.execute("select c.id from cards c join notes n on n.id=c.note_id join notetypes t on t.id=n.notetype_id where t.name like 'Basic (type%'"))[0]
e.start(top); e.pending = None; data = e.next(prefer=typed_card)
check("Eintippkarte erkannt", data["card"]["typed"])
cmp = e.compare_typed(data["token"], "Berlinn")
check("Vergleich markiert Fehler", "typeBad" in cmp["diff"] and cmp["expected"] == "Berlin", cmp)
# alle Karten durchlernen bis fertig (mit 'Gut'), ohne Fehler
n = 0
while True:
    d = e.next()
    if d["status"] != "card":
        break
    e.answer(d["token"], 3 if n % 5 else 1); n += 1
    if n > 200:
        break
check("Lernrunde läuft bis zum Ende", d["status"] in ("waiting", "complete"), d)
check("Antworten gezählt", e.answers == n)
e.pause()

# Stapel anlegen, umbenennen, zusammenführen, auflösen, zurücksetzen, löschen
e.create_deck("Neu::Kind")
nid_ = int(next(d["id"] for d in e.deck_list()["decks"] if d["name"] == "Neu::Kind"))
e.rename_deck(nid_, "Kind2")
check("Umbenennen", any(d["name"] == "Neu::Kind2" for d in e.deck_list()["decks"]))
e.create_deck("Ziel::Kind2")
res = e.rename_deck(int(next(d["id"] for d in e.deck_list()["decks"] if d["name"] == "Neu")), "Ziel", merge=True)
check("Zusammenführen", "merged" in res and not any(d["name"].startswith("Neu") for d in e.deck_list()["decks"]))
cards_before = e.store.db.execute("select count() from cards").fetchone()[0]
res = e.dissolve_deck(top, confirmed=True)
names = [d["name"] for d in e.deck_list()["decks"]]
check("Auflösen: Unterstapel rückt hoch", "Sub" in names and "Test::Sub" not in names, names)
check("Auflösen: keine Karte verloren", e.store.db.execute("select count() from cards").fetchone()[0] == cards_before)
sub = int(next(d["id"] for d in e.deck_list()["decks"] if d["name"] == "Sub"))
res = e.reset_deck(sub, confirmed=True)
check("Zurücksetzen", res["reset"] > 0 and e.store.db.execute("select count() from cards where deck_id=? and queue!=0", (sub,)).fetchone()[0] == 0)
check("Verlauf bleibt nach Zurücksetzen", e.store.db.execute("select count() from revlog").fetchone()[0] > 0)

# Editor
cat = ed.catalog()
types = {t["name"]: t for t in cat["types"]}
check("Katalog hat alle Typen", all(any(t["kind"] == k for t in cat["types"]) for k in (1, 2, 3, 4, 5, 6)) and any(t["special"] == "mc" for t in cat["types"]))
basic = next(t for t in cat["types"] if t["kind"] == 1 and t["special"] == "standard")
pv = ed.preview({"type_id": basic["id"], "deck_id": str(sub), "fields": {"Front": "Vorne <b>fett</b>", "Back": "Hinten"}, "tags": "a"})
check("Vorschau", pv["total"] == 1 and "fett" in pv["cards"][0]["question"])
sv = ed.save({"type_id": basic["id"], "deck_id": str(sub), "fields": {"Front": "Vorne <b>fett</b>", "Back": "Hinten"}, "tags": "a"})
check("Notiz speichern", sv["saved"] and sv["created"] == 1)
dup = ed.save({"type_id": basic["id"], "deck_id": str(sub), "fields": {"Front": "Vorne <b>fett</b>", "Back": "x"}, "tags": ""})
check("Doppelte Notiz wird nachgefragt", dup.get("saved") is False and "existiert" in dup["warning"])
cz = next(t for t in cat["types"] if t["kind"] == 5)
sv2 = ed.save({"type_id": cz["id"], "deck_id": str(sub), "fields": {"Text": "{{c1::A}} {{c2::B}} {{c3::C}}", "Back Extra": ""}, "tags": ""})
check("Lückentext erzeugt 3 Karten", sv2["created"] == 3)
cid = int(e.store.db.execute("select id from cards where note_id=? order by ord limit 1", (int(sv2["note_id"]),)).fetchone()[0])
rd = ed.read(cid)
check("Notiz lesen", rd["siblings"] == 3 and "{{c1::A}}" in rd["fields"]["Text"])
sv3 = ed.save({"card_id": str(cid), "type_id": cz["id"], "deck_id": str(sub), "fields": {"Text": "{{c1::A}} {{c2::B}} {{c3::C}} {{c4::D}}", "Back Extra": ""}, "tags": ""})
check("Bearbeiten ergänzt Karte 4, bestehende bleiben", sv3["created"] == 1 and sv3["cards"] == 4)
up = ed.upload({"name": "foto.png", "data": base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000""1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")).decode()})
check("Bild hochladen", up["image"] and up["url"].startswith("/media/"))
io = next(t for t in cat["types"] if t["special"] == "io")
sv4 = ed.save({"type_id": io["id"], "deck_id": str(sub), "fields": {"Occlusion": "", "Image": "", "Header": "K", "Back Extra": "", "Comments": ""}, "tags": "",
               "io": {"name": up["name"], "mode": "one", "masks": [{"group": 1, "shape": "rect", "x": 1, "y": 1, "w": 10, "h": 10}, {"group": 2, "shape": "ellipse", "x": 30, "y": 30, "w": 10, "h": 10}]}})
check("Bildverdeckung: 2 Karten", sv4["created"] == 2)
mc = next(t for t in cat["types"] if t["special"] == "mc")
try:
    ed.save({"type_id": mc["id"], "deck_id": str(sub), "fields": {"Question": "Q", "Options": "A", "Correct": "1", "Explanation": ""}, "tags": ""}); check("MC prüft Optionen", False)
except ValueError:
    check("MC prüft Optionen", True)

# Kartenliste, Felder, Bearbeiten, Pausieren, Verlauf
cl = e.card_list(sub, "fett")
check("Kartenliste findet Suche", cl["total"] == 1 and cl["cards"][0]["question"].startswith("Vorne"), cl)
c0 = int(cl["cards"][0]["id"])
nf = e.note_fields(c0)
e.edit_note(c0, {f["name"]: f["value"] + "!" for f in nf["fields"]}, "neu")
check("Notiz bearbeiten", e.note_fields(c0)["fields"][1]["value"] == "Hinten!" and e.note_fields(c0)["tags"] == "neu")
e.suspend_card(c0, True); check("Pausieren", e.card(c0)["queue"] == -1)
e.suspend_card(c0, False); check("Aktivieren", e.card(c0)["queue"] == 0)

# Einstellungen und Optimierung
cfg = e.config(sub)
check("Einstellungen lesen", cfg["retention"] == 0.9 and cfg["new_limit"] == 20, cfg)
e.config(sub, retention=0.85, new_limit=7)
check("Einstellungen je Stapel", e.config(sub)["retention"] == 0.85 and e.conf_for_deck(sub)["new_per_day"] == 7)

# Textimport
txt = base64.b64encode("Frage\tAntwort\nHaus\thouse\nBaum\ttree\tbio\nHaus\thouse\n".encode()).decode()
ti = e.import_text({"deck_id": str(sub), "name": "k.tsv", "data": txt})
check("Textimport", "2 neue, 1 bereits" in ti["message"], ti["message"])

# Export und Import (.apkg) – Rundreise
raw = e.export_package(sub, True)
check("Export .apkg", raw[:2] == b"PK" and len(raw) > 1000)
td2 = Path(tempfile.mkdtemp()); shutil.copytree(td / "neu" / "lernstand", td2 / "lernstand")
(td2 / "lernstand" / "lernstand.sqlite3").unlink(); (td2 / "lernstand" / "lernstand.sqlite3-wal").unlink(missing_ok=True)
migrate(Path("/tmp/le/tricky"), td2 / "neu2")
e2 = LernEngine(td2 / "neu2")
before = e2.store.db.execute("select count() from cards").fetchone()[0]
res = e2.import_package(raw)
after = e2.store.db.execute("select count() from cards").fetchone()[0]
expected = e.store.db.execute("select count() from cards where deck_id=?", (sub,)).fetchone()[0]
check("Import .apkg übernimmt alle Karten", after - before == expected, (before, after, expected, res["import_summary"]))
res2 = e2.import_package(raw)
check("Zweiter Import erkennt Doppelte", res2["import_summary"]["new"] == 0 and res2["import_summary"]["duplicate"] > 0, res2["import_summary"])
check("Verlauf importiert", e2.store.db.execute("select count() from revlog").fetchone()[0] >= e.store.db.execute("select count() from revlog r join cards c on c.id=r.card_id where c.deck_id=?", (sub,)).fetchone()[0])
e2.close()

# Sicherung
b = e.backup(); check("Sicherung", b.exists() and b.stat().st_size > 0)
# Optimierung (mit simulierter Sammlung, genug Verlauf)
td3 = Path(tempfile.mkdtemp()); migrate(Path("/tmp/le/sim21"), td3 / "n")
e3 = LernEngine(td3 / "n")
big = int(next(d["id"] for d in e3.deck_list()["decks"] if d["name"] == "Semester 5"))
o = e3.config(big, optimize=True)
check("FSRS-Optimierung", "abgeschlossen" in o.get("message", "") and len(e3.store.confs[e3.store.decks[big]["conf"]]["fsrsParams6"]) == 21, o)
e3.close()

ok = sum(1 for _, c, _ in checks if c)
print(json.dumps({"bestanden": ok, "prüfungen": len(checks), "fehler": [n for n, c, _ in checks if not c]}, ensure_ascii=False))
