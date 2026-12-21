"""Lernt 90 Tage lang mit der eigenen Engine über die normale Schnittstelle (Uhr simuliert)
und prüft Grundregeln: keine Karte geht verloren, alles Fällige wird abgearbeitet,
jede Antwort steht genau einmal im Verlauf, Limits für neue Karten werden eingehalten."""
import random, shutil, sys, tempfile, time as _t
from pathlib import Path
sys.path.insert(0, "/home/claude/lernengine/py"); sys.path.insert(0, "/home/claude/day-by-day/engine")
import lernengine as LE
from anki_bruecke import migrate
td = Path(tempfile.mkdtemp()); migrate(Path(sys.argv[1]), td / "n")
clock = [_t.time()]
LE.time = type("T", (), {"time": staticmethod(lambda: clock[0])})()
e = LE.LernEngine(td / "n"); rnd = random.Random(9)
db = e.store.db
total = db.execute("select count() from cards").fetchone()[0]
problems = []; answers = 0
for day in range(90):
    today, nda, now = e.timing()
    newlim = {d: e.conf_for_deck(d)["new_per_day"] for d in e.store.decks}
    roots = [d for d in e.store.decks.values() if "::" not in d["name"]]
    before_new = dict(db.execute("select deck_id,count() from cards where queue=0 group by deck_id").fetchall())
    for root in roots:
        r = e.start(root["id"])
        while r["status"] == "card":
            r = e.answer(r["token"], rnd.choices([1, 2, 3, 4], [.1, .12, .68, .1])[0]); answers += 1
            clock[0] += 8
        e.pause()
    after_new = dict(db.execute("select deck_id,count() from cards where queue=0 group by deck_id").fetchall())
    for d, n in before_new.items():
        if n - after_new.get(d, 0) > newlim[d]:
            problems.append(("Neu-Limit überschritten", day, d))
    left = db.execute("select count() from cards where queue=2 and due<=?", (today,)).fetchone()[0]
    if left:
        problems.append(("Fällige Wiederholungen übrig", day, left))
    clock[0] = nda + 3600 * (rnd.randint(0, 10))  # nächster Tag
assert db.execute("select count() from cards").fetchone()[0] == total
print({"Tage": 90, "Antworten": answers, "Verlauf": db.execute("select count() from revlog").fetchone()[0], "Probleme": problems[:5], "Anzahl Probleme": len(problems)})
