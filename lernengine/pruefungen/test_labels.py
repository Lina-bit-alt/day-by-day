import sys, shutil, tempfile
sys.path.insert(0, "py")
from lernengine import fmt_span
from anki.collection import Collection
ok = tot = 0; bad = []
for src in sys.argv[1:]:
    td = tempfile.mkdtemp(); shutil.copy2(src + "/collection.anki2", td + "/c.anki2")
    col = Collection(td + "/c.anki2")
    for cid in col.db.list("select id from cards where queue>=0"):
        st = col._backend.get_scheduling_states(cid)
        labels = col.sched.describe_next_states(st)
        for g, lab in zip(("again", "hard", "good", "easy"), labels):
            n = getattr(st, g).normal; k = n.WhichOneof("kind"); o = getattr(n, k)
            if k == "learning": mine = fmt_span(o.scheduled_secs, True)
            elif k == "relearning": mine = fmt_span(o.learning.scheduled_secs, True)
            else: mine = fmt_span(o.scheduled_days * 86400, False)
            tot += 1; ok += mine == lab
            if mine != lab and len(bad) < 8: bad.append((lab, mine, k))
    col.close()
print(ok, "/", tot, bad)
