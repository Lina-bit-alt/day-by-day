"""V38.1: Stapelübersicht – Karten eines Stapels durchsuchen, nach Status filtern und beide Seiten ansehen."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from server import open_engine
from lerneditor import add_simple_note

with tempfile.TemporaryDirectory() as t:
    e, ed = open_engine(Path(t))
    a = int(e.create_deck("Statistik")["created"]); a2 = int(e.create_deck("Statistik::Seminar")["created"])
    for did, q, ans in ((a, "Was ist Varianz?", "Streuung um den Mittelwert"), (a2, "Was bedeutet Fitten?", "Parameter wählen"), (a, "Was ist ein Median?", "Mittlerer Wert")):
        add_simple_note(e, {"deck_id": did, "type": "basic", "question": q, "answer": ans})
    r = e.card_list(a)
    assert r["total"] == 3 and r["counts"]["all"] == 3 and r["counts"]["new"] == 3, r["counts"]   # mit Unterstapel
    assert all(c["answer"] and c["state"] == "new" for c in r["cards"]), r["cards"]
    assert "Streuung" in next(c for c in r["cards"] if "Varianz" in c["question"])["answer"]   # Rückseite ohne Vorderseite
    assert e.card_list(a, "streuung")["total"] == 1          # Suche auch in der Rückseite
    assert e.card_list(a, "was fitten")["total"] == 1        # alle Wörter müssen vorkommen
    cid = r["cards"][0]["id"]
    e.suspend_card(cid, True)
    f = e.card_list(a, "", 0, "suspended")
    assert f["total"] == 1 and f["cards"][0]["suspended"] and f["status"] == "suspended" and f["counts"]["suspended"] == 1
    assert e.card_list(a, "", 0, "new")["total"] == 2
    assert e.card_list(a, "", 0, "unsinn")["status"] == "all"   # unbekannter Filter fällt auf „Alle“ zurück
    p = e.card_preview(cid)
    assert p["question"] and p["answer"] and p["suspended"] and p["reps"] == 0 and p["deck"].startswith("Statistik"), p
print("PASS Stapelübersicht: Suche in Vorder- und Rückseite, Statusfilter mit Zählern, Kartenvorschau beider Seiten")
