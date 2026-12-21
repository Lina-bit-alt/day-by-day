"""Beantwortet zufällige Karten mit der echten Anki-Engine (auf einer Kopie)
und hält Zustand vorher, nachher und den Verlaufseintrag fest."""
import json, random, shutil, sys, tempfile
from pathlib import Path
from anki.collection import Collection
src, out, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
td = tempfile.mkdtemp(); shutil.copy2(Path(src) / "collection.anki2", Path(td) / "collection.anki2")
col = Collection(str(Path(td) / "collection.anki2")); rnd = random.Random(5)
cols = "id,did,type,queue,due,ivl,factor,reps,lapses,left,data,odid"
def row(cid):
    r = dict(zip(cols.split(","), col.db.first(f"select {cols} from cards where id=?", cid)))
    r["data"] = json.loads(r["data"] or "{}"); return r
confs = {c["id"]: c for c in col.decks.all_config()}
recs = []
ids = col.db.list("select id from cards where queue >= 0")
for i in range(n):
    cid = rnd.choice(ids); before = row(cid)
    conf = col.decks.config_dict_for_deck_id(before["odid"] or before["did"])
    today, cutoff = col.sched.today, col.sched.day_cutoff
    rating = rnd.choice([1, 2, 3, 3, 3, 4])
    card = col.get_card(cid); card.start_timer()
    col.sched.answerCard(card, rating)
    after = row(cid)
    log = dict(zip(["id", "ease", "ivl", "lastIvl", "factor", "type"], col.db.first("select id,ease,ivl,lastIvl,factor,type from revlog where cid=? order by id desc limit 1", cid)))
    recs.append({"before": before, "after": after, "log": log, "rating": rating, "today": today, "nextDayAt": cutoff, "confId": conf["id"]})
json.dump({"confs": confs, "records": recs}, open(out, "w")); col.close(); print(len(recs), "Antworten")
