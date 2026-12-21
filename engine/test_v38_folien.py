"""V38: Karteikarten aus Folien (KI-Vorschläge, Prüfung der Antworten) und Update-Prüfung – ohne Netz."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from documents_store import DocumentsStore
from exams import ExamStore
import server

ok = []
def check(c, label):
    assert c, label
    ok.append(label)
def fails(fn, label):
    try:
        fn()
    except ValueError:
        ok.append(label); return
    raise AssertionError(label)

with tempfile.TemporaryDirectory() as t:
    docs = DocumentsStore(Path(t) / "d.sqlite3")
    docs.save({"folders": [], "modules": [{"id": "m1", "name": "Statistik", "courses": []}]}, 0)
    did = docs.upload({"module_id": "m1", "filename": "VL7.pdf", "title": "VL 7", "category": "Sonstiges"}, b"%PDF-1.4 fake")["id"]
    sent = {}
    def fake(key, model, content, structured, name, max_tokens):
        sent.update(content=content, name=name, structured=structured)
        return {"cards": [{"front": "Was ist ein Residuum?", "back": "Differenz zwischen Beobachtung und Vorhersage.", "location": "Folie 3"},
                          {"front": "Was ist ein  Residuum ?", "back": "Duplikat", "location": "Folie 3"},
                          {"front": "", "back": "leer", "location": ""},
                          {"front": "Was misst R²?", "back": "Erklärte Varianz.\nZwischen 0 und 1.", "location": "nicht eindeutig"}]}
    ex = ExamStore(Path(t) / "e.sqlite3", docs, transport=fake)
    base = {"document_id": did, "count": 5, "pages": "3–7", "focus": "Regression"}
    fails(lambda: ex.cards_suggest({**base, "method": "api", "consent": True}), "ohne KI-Verbindung abgelehnt")
    ex.key = "sk-test"
    fails(lambda: ex.cards_suggest({**base, "method": "api"}), "ohne Zustimmung abgelehnt")
    fails(lambda: ex.cards_suggest({**base, "count": 7, "method": "api", "consent": True}), "ungültige Anzahl abgelehnt")
    fails(lambda: ex.cards_suggest({**base, "pages": "1; rm -rf", "method": "api", "consent": True}), "ungültige Seitenangabe abgelehnt")
    fails(lambda: ex.cards_suggest({**base, "document_id": "unbekannt", "method": "api", "consent": True}), "unbekanntes Dokument abgelehnt")
    r = ex.cards_suggest({**base, "method": "api", "consent": True})
    check(sent["name"] == "flashcards" and any(c.get("type") == "input_file" for c in sent["content"]), "Dokument als Datei an die KI übergeben")
    instr = sent["content"][-1]["text"]
    check("3–7" in instr and "Regression" in instr and "genau 5" in instr, "Seiten, Schwerpunkt und Anzahl in der Anweisung")
    check([c["front"] for c in r["cards"]] == ["Was ist ein Residuum?", "Was misst R²?"], "Duplikate und leere Karten entfernt")
    check(r["document"]["title"] == "VL 7", "Dokumenttitel zurückgegeben")
    p = ex.card_prompt(base)["prompt"]
    check("cards" in p and "front" in p, "Prompt für externen KI-Chat")
    r = ex.cards_suggest({**base, "method": "import", "package": "```json\n" + json.dumps({"cards": [{"front": "A?", "back": "a", "location": "S. 1"}]}) + "\n```"})
    check(r["cards"][0]["front"] == "A?", "Import aus KI-Chat (auch mit Codeblock)")
    fails(lambda: ex.cards_suggest({**base, "method": "import", "package": "kein json"}), "kaputte Antwort abgelehnt")
    ex.close(); docs.close()

# Update-Prüfung ohne Netz
rel = lambda tag, dmg="https://github.com/Lina-bit-alt/day-by-day/releases/download/v{0}/Day-by-Day-{0}.dmg": (lambda: {"tag_name": "v" + tag, "html_url": "https://github.com/Lina-bit-alt/day-by-day/releases/tag/v" + tag, "body": "Neu", "assets": [{"name": f"Day-by-Day-{tag}.dmg", "browser_download_url": dmg.format(tag)}]})
cur = server.app_version()
check(bool(cur), "installierte Version aus Info.plist gelesen")
check(server.update_check(True, rel("999.0"))["newer"], "neuere Version erkannt")
check(not server.update_check(True, rel(cur))["newer"], "gleiche Version ist kein Update")
check(server.update_check(True, rel("999.0", "https://evil.example/{0}.dmg"))["dmg"] == "", "fremde Download-Adresse verworfen")
def boom(): raise OSError("offline")
fails(lambda: server.update_check(True, boom), "ohne Netz verständliche Meldung")
print("PASS Folien+Updates: " + ", ".join(ok))
