"""Liest aus einer Kopie einer Anki-Sammlung für jede Karte den Zustand und
Ankis eigene Berechnung der vier nächsten Zustände (Vergleichsgrundlage).

Optional (--mischen): fügt neue Karten hinzu und beantwortet einen Teil der
Karten einmal, damit auch Lernschritte und Wiederlernen vorkommen.
"""
import json, random, shutil, sys, tempfile, time
from pathlib import Path
from anki.collection import Collection

def load_state(s):
    kind = s.WhichOneof("kind") if hasattr(s, "WhichOneof") else None
    n = s.normal
    k = n.WhichOneof("kind")
    obj = getattr(n, k)
    out = {"kind": {"new": "new", "learning": "learn", "review": "review", "relearning": "relearn"}[k]}
    if k == "learning":
        out.update(secs=obj.scheduled_secs, left=obj.remaining_steps, mem=[obj.memory_state.stability, obj.memory_state.difficulty])
    elif k == "review":
        out.update(days=obj.scheduled_days, lapses=obj.lapses, mem=[obj.memory_state.stability, obj.memory_state.difficulty])
    elif k == "relearning":
        out.update(secs=obj.learning.scheduled_secs, left=obj.learning.remaining_steps, days=obj.review.scheduled_days,
                   lapses=obj.review.lapses, mem=[obj.learning.memory_state.stability, obj.learning.memory_state.difficulty])
    return out

def main(src, out, mix):
    td = tempfile.mkdtemp()
    shutil.copy2(Path(src) / "collection.anki2", Path(td) / "collection.anki2")
    col = Collection(str(Path(td) / "collection.anki2"))
    rnd = random.Random(11)
    if mix:
        basic = col.models.by_name("Basic")
        did = col.decks.id("Semester 5::Biopsychologie::Neuroanatomie")
        for i in range(60):
            n = col.new_note(basic); n["Front"] = f"Neu {i}"; n["Back"] = "x"; col.add_note(n, did)
        ids = list(col.db.list("select id from cards where queue in (0,2) order by random() limit 400"))
        for cid in ids:
            card = col.get_card(cid)
            card.start_timer()
            col.sched.answerCard(card, rnd.choice([1, 1, 2, 3, 4]))
    today, cutoff = col.sched.today, col.sched.day_cutoff
    confs = {c["id"]: c for c in col.decks.all_config()}
    cards = []
    for cid, did, typ, queue, due, ivl, left, lapses, reps, data, odid in col.db.execute(
            "select id,did,type,queue,due,ivl,left,lapses,reps,data,odid from cards where queue >= 0"):
        d = json.loads(data or "{}")
        conf = col.decks.config_dict_for_deck_id(odid or did)
        st = col._backend.get_scheduling_states(cid)
        lrt = d.get("lrt")
        cards.append({
            "id": cid, "type": typ, "queue": queue, "due": due, "ivl": ivl, "left": left, "lapses": lapses, "reps": reps,
            "memory": {"stability": d["s"], "difficulty": d["d"]} if "s" in d else None,
            "lrtDay": (today - (cutoff - 1 - lrt) // 86400) if lrt else None,
            "dueIvlDay": (due - ivl) if typ == 2 else None,
            "confId": conf["id"],
            "anki": {k: load_state(getattr(st, k)) for k in ("again", "hard", "good", "easy")},
            "current": str(st.current).replace("\n", " "),
        })
    json.dump({"today": today, "confs": confs, "cards": cards}, open(out, "w"))
    col.close()
    print(f"{len(cards)} Karten, heute = Tag {today}")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--mischen" in sys.argv)
