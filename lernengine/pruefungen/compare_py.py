"""Prüft den Python-Kern mit denselben Anki-Daten wie den JavaScript-Kern."""
import json, sys
sys.path.insert(0, "py")
import lernkern as K
near = lambda a, b: abs(a - b) <= 1e-3 * max(1, abs(b))
def states(path):
    d = json.load(open(path)); ok = bad = 0
    for c in d["cards"]:
        conf = K.read_config(d["confs"][str(c["confId"])])
        last = c["lrtDay"] if c["lrtDay"] is not None else c["dueIvlDay"]
        m = K.next_states({**c, "last_review_day": last}, d["today"], conf)
        for g in K.GRADES:
            a, x = c["anki"][g], m[g]; good = a["kind"] == x["kind"]
            if a.get("mem") and not (near(x["memory"]["stability"], a["mem"][0]) and near(x["memory"]["difficulty"], a["mem"][1])): good = False
            if a.get("secs") is not None and x.get("secs") is not None and a["secs"] != x["secs"]: good = False
            if a["kind"] == "review" == x["kind"]:
                r = x.get("range")
                if g == "good" and "range_after" in x: r = x["range_after"](c["anki"]["hard"]["days"])
                if g == "easy" and "range_after" in x: r = x["range_after"](c["anki"]["good"]["days"])
                if r and not (r[0] <= a["days"] <= r[1]): good = False
                if not r and a["days"] != x["days"]: good = False
            ok += good; bad += not good
    return ok, ok + bad
def answers(path):
    d = json.load(open(path)); ok = 0
    for r in d["records"]:
        b, a = r["before"], r["after"]; dd = b["data"]
        conf = K.read_config(d["confs"][str(r["confId"])])
        now = r["log"]["id"] // 1000
        card = {**b, "memory": {"stability": dd["s"], "difficulty": dd["d"]} if "s" in dd else None, "last_review": dd.get("lrt")}
        n, log, st = K.answer(card, r["rating"], r["today"], r["nextDayAt"], now, conf, force_days=a["ivl"] if a["queue"] == 2 else None)
        same = all([n["type"] == a["type"], n["queue"] == a["queue"], n["ivl"] == a["ivl"], n["left"] == a["left"], n["reps"] == a["reps"],
                    n["lapses"] == a["lapses"], n.get("factor") == a["factor"], near(n["memory"]["stability"], a["data"]["s"]),
                    near(n["memory"]["difficulty"], a["data"]["d"]), log["ivl"] == r["log"]["ivl"], log["last_ivl"] == r["log"]["lastIvl"],
                    log["type"] == r["log"]["type"], log["factor"] == r["log"]["factor"]])
        if st["kind"] == "review" or n["queue"] == 3: same &= n["due"] == a["due"]
        else: same &= now - 3 <= a["due"] - (-log["ivl"]) <= now + 300
        ok += same
    return ok, len(d["records"])
for p in sys.argv[1:]:
    print(p, "Zustände" if "states" in p or "/st_" in p else "Antworten", (states if ("states" in p or "/st_" in p) else answers)(p))
