"""V38.1: Lernblock mit mehreren Stapeln – eine Lernsitzung über alle gewählten Stapel (samt Unterstapeln)."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from server import open_engine
from lerneditor import add_simple_note

with tempfile.TemporaryDirectory() as t:
    e, ed = open_engine(Path(t))
    a = int(e.create_deck("Statistik")["created"]); a2 = int(e.create_deck("Statistik::Seminar")["created"])
    b = int(e.create_deck("KLIPS")["created"]); c = int(e.create_deck("Anderes")["created"])
    for did, q in ((a, "A1"), (a2, "A2"), (b, "B1"), (c, "C1")):
        add_simple_note(e, {"deck_id": did, "type": "basic", "question": q, "answer": q.lower()})
    s = e.start(a, [b, a, b])
    assert s["status"] == "card" and s["deck"] == "Statistik + KLIPS", s["deck"]
    assert s["counts"]["new"] == 3, s["counts"]          # A1, A2 (Unterstapel), B1 – nicht C1
    seen = set()
    while s["status"] == "card":
        seen.add(s["card"]["question"].strip()[:2] if False else e.note(int(s["card"]["note_id"]))["fields"]["Front"])
        s = e.answer(s["token"], 4)
    assert seen == {"A1", "A2", "B1"}, seen
    assert s["today"]["cards"] == 3 and s["today"]["ms"] >= 0, s.get("today")   # Lernzeit des Tages
    s = e.start(c)                                       # ohne weitere Stapel wie bisher
    assert s["deck"] == "Anderes" and s["counts"]["new"] == 1 and s["today"]["cards"] == 3
    try:
        e.start(a, [999999]); raise AssertionError("unbekannter Stapel angenommen")
    except ValueError:
        pass
    e.close() if hasattr(e, "close") else None
print("PASS Lernblock: mehrere Stapel samt Unterstapeln in einer Sitzung, ohne Fremdstapel, Einzelstapel unverändert, Lernzeit des Tages")
