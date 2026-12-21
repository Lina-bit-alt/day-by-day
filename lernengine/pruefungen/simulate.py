"""Erzeugt mit der echten Anki-Engine eine Testsammlung mit Lernverlauf."""
import random, sys, shutil
from pathlib import Path
from anki.collection import Collection
out = Path(sys.argv[1]); days = int(sys.argv[2]) if len(sys.argv) > 2 else 120
if out.exists(): shutil.rmtree(out)
out.mkdir(parents=True)
col = Collection(str(out / "collection.anki2"))
col.set_config("fsrs", True)
rnd = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 7)
tree = ["Semester 5::Biopsychologie::Neuroanatomie", "Semester 5::Biopsychologie::Hormone", "Semester 5::Pharmakologie", "Semester 5::Persönlichkeitspsychologie", "Statistik"]
ids = {n: col.decks.id(n) for n in tree}
# eigene Optionen für einen Stapel (andere Behaltensrate und Limit)
conf = col.decks.add_config_returning_id("Pharma streng")
c = col.decks.get_config(conf); c["desiredRetention"] = 0.95; c["new"]["perDay"] = 12; col.decks.update_config(c)
d = col.decks.get(ids["Semester 5::Pharmakologie"]); d["conf"] = conf; col.decks.save(d)
# dritte Optionsgruppe: lange Lernschritte, keine Wiederlernschritte, Höchstabstand 180 Tage
conf3 = col.decks.add_config_returning_id("Lange Schritte")
c = col.decks.get_config(conf3); c["new"]["delays"] = [1.0, 30.0, 180.0, 2880.0]; c["lapse"]["delays"] = []; c["rev"]["maxIvl"] = 180; c["desiredRetention"] = 0.85
col.decks.update_config(c)
d = col.decks.get(ids["Statistik"]); d["conf"] = conf3; col.decks.save(d)
mm = col.models
basic, rev, typ, cloze = (mm.by_name(n) for n in ("Basic", "Basic (and reversed card)", "Basic (type in the answer)", "Cloze"))
(out / "collection.media").mkdir(exist_ok=True)
img = col.media.write_data("neuron.png", bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000" "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"))
n_notes = 0
for deck, did in ids.items():
    for i in range(140):
        kind = rnd.random()
        if kind < .55: m, f = basic, {"Front": f"{deck} Frage {i}", "Back": f"Antwort {i}" + (f' <img src="{img}">' if i % 25 == 0 else "")}
        elif kind < .7: m, f = rev, {"Front": f"{deck} Begriff {i}", "Back": f"Definition {i}"}
        elif kind < .8: m, f = typ, {"Front": f"{deck} Eintippen {i}", "Back": f"wort{i}"}
        else: m, f = cloze, {"Text": f"{deck} Satz {i} mit {{{{c1::Lücke A}}}} und {{{{c2::Lücke B}}}}" + (r" und \(x^2\)" if i % 10 == 0 else "")}
        note = col.new_note(m)
        for k, v in f.items(): note[k] = v
        note.tags = ["Klausur"] if i % 3 == 0 else []
        col.add_note(note, did); n_notes += 1
weights = [.1, .12, .68, .1]
answers = 0
for day in range(days):
    for did in ids.values():
        col.decks.select(did)
        while True:
            card = col.sched.getCard()
            if not card: break
            ease = rnd.choices([1, 2, 3, 4], weights)[0]
            if rnd.random() < .001: col.sched.suspend_cards([card.id]); continue
            col.sched.answerCard(card, ease); answers += 1
    if day % 30 == 29: print("Tag", day + 1, "Antworten", answers, flush=True)
    # Zeit einen Tag weiterdrehen: alles Vergangene rückt einen Tag zurück
    col.db.execute("update col set crt = crt - 86400")
    col.db.execute("update revlog set id = -(id - 86400000)"); col.db.execute("update revlog set id = -id")
    col.db.execute("update cards set due = due - 86400 where queue in (1, 4)")
    col.db.execute("update cards set data = json_set(data, '$.lrt', json_extract(data, '$.lrt') - 86400) where json_extract(data, '$.lrt') is not null")
    col.close(); col = Collection(str(out / "collection.anki2"))
print("Notizen", n_notes, "Karten", col.card_count(), "Verlauf", col.db.scalar("select count() from revlog"))
col.close()
