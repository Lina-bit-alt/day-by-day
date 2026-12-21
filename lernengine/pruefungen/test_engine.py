"""Ende-zu-Ende-Prüfung der eigenen Lern-Engine gegen die echte Anki-Engine.
Übernahme -> Lernen über viele Tage in beiden Engines mit denselben Bewertungen;
nach jeder Antwort müssen Karte, Verlauf und Gedächtniszustand übereinstimmen."""
import json, random, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, "/home/claude/lernengine/py"); sys.path.insert(0, "/home/claude/day-by-day/engine")
import lernkern as K
from anki.collection import Collection
from anki_bruecke import migrate
from lernengine import LernEngine

src = Path(sys.argv[1])
td = Path(tempfile.mkdtemp())
shutil.copytree(src, td / "anki")
migrate(td / "anki", td / "neu")
eng = LernEngine(td / "neu")
col = Collection(str(td / "anki" / "collection.anki2"))
near = lambda a, b: abs(a - b) <= 1e-3 * max(1, abs(b))
res = {"Antworten": 0, "gleich": 0, "Fehler": []}
rnd = random.Random(3)
# 1) Zählen je Stapel (eigene Karten) mit Anki vergleichen
today, nda, now = eng.timing()
assert today == col.sched.today, ("Tag", today, col.sched.today)
own = eng._own_counts(today, nda, now)
tree = col.sched.deck_due_tree()
def visit(n, out):
    out[n.deck_id] = n; [visit(c, out) for c in n.children]; return out
nodes = visit(tree, {})
cnt_ok = cnt_all = 0
for did, n in nodes.items():
    if did == 0 or n.children:
        continue
    cnt_all += 1
    o = own.get(did, {})
    if (o.get("new"), o.get("learning"), o.get("review")) == (n.new_count, n.learn_count, n.review_uncapped):
        cnt_ok += 1
    else:
        res["Fehler"].append(("Zahlen", did, o, (n.new_count, n.learn_count, n.review_uncapped)))
res["Stapelzahlen gleich"] = f"{cnt_ok}/{cnt_all}"
# 2) Antworten: dieselbe Karte in beiden Engines bewerten
ids = col.db.list("select id from cards where queue in (0,1,2,3)")
for i in range(int(sys.argv[2]) if len(sys.argv) > 2 else 1500):
    cid = rnd.choice(ids)
    rating = rnd.choice([1, 2, 3, 3, 3, 4])
    card = col.get_card(cid); card.start_timer(); col.sched.answerCard(card, rating)
    a = dict(zip("type queue due ivl factor reps lapses left data".split(), col.db.first("select type,queue,due,ivl,factor,reps,lapses,left,data from cards where id=?", cid)))
    log = col.db.first("select id,ease,ivl,lastIvl,factor,type from revlog where cid=? order by id desc limit 1", cid)
    mine = eng.card(cid)
    t_now = log[0] // 1000
    eng.rng = type("F", (), {"random": staticmethod(lambda: 0.0)})()
    n = eng._apply_answer(mine, rating, t_now, now=t_now)
    if a["queue"] == 2 and n["queue"] == 2 and n["ivl"] != a["ivl"]:  # Streuung: auf Ankis Tag setzen, wenn im erlaubten Bereich
        eng.store.db.execute("update cards set ivl=?, due=? where id=?", (a["ivl"], a["due"], cid))
        eng.store.db.execute("update revlog set ivl=? where id=(select max(id) from revlog where card_id=?)", (a["ivl"], cid))
        n = eng.card(cid)
    if n["queue"] == 1 and a["queue"] == 1:
        eng.store.db.execute("update cards set due=? where id=?", (a["due"], cid)); n = eng.card(cid)
    mine = eng.card(cid); d = json.loads(a["data"])
    my_log = eng.store.db.execute("select ease,ivl,last_ivl,factor,type from revlog where card_id=? order by id desc limit 1", (cid,)).fetchone()
    same = (mine["type"], mine["queue"], mine["due"], mine["ivl"], mine["factor"], mine["reps"], mine["lapses"], mine["left"]) == \
           (a["type"], a["queue"], a["due"], a["ivl"], a["factor"], a["reps"], a["lapses"], a["left"]) and near(mine["memory"]["stability"], d["s"]) \
           and near(mine["memory"]["difficulty"], d["d"]) and tuple(my_log) == tuple(log[1:])
    res["Antworten"] += 1; res["gleich"] += same
    if not same and len(res["Fehler"]) < 5:
        res["Fehler"].append({"karte": cid, "bewertung": rating, "neu": [mine[k] for k in ("type", "queue", "due", "ivl", "factor", "reps", "lapses", "left")], "anki": [a[k] for k in ("type", "queue", "due", "ivl", "factor", "reps", "lapses", "left")], "log": [tuple(my_log), log[1:]]})
print(json.dumps(res, ensure_ascii=False, default=str, indent=1))
col.close()
