"""Day by Day – eigene Lern-Engine, Planungskern (Python, für den Mac).

Gleiche Regeln wie engine/core.js (für das iPad) und wie Anki:
FSRS 6 (Formeln wie ts-fsrs/fsrs-rs), Lernschritte, Streuung und
Mindestabstände nach rslib/src/scheduler/states. Beide Umsetzungen werden mit
denselben Prüfungen gegen die echte Anki-Engine verglichen.
"""
import math

DAY = 86400
TYPE_NEW, TYPE_LEARN, TYPE_REVIEW, TYPE_RELEARN = 0, 1, 2, 3
Q_SUSPENDED, Q_SCHED_BURIED, Q_USER_BURIED, Q_NEW, Q_LEARN, Q_REVIEW, Q_DAY_LEARN = -1, -2, -3, 0, 1, 2, 3
DEFAULT_W = [0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194, 0.001, 1.8722, 0.1666, 0.796, 1.4835,
             0.0614, 0.2629, 1.6483, 0.6014, 1.8729, 0.5425, 0.0912, 0.0658, 0.1542]
S_MIN, S_MAX = 0.001, 36500.0
FUZZ_RANGES = ((2.5, 7.0, 0.15), (7.0, 20.0, 0.1), (20.0, float("inf"), 0.05))
GRADES = ("again", "hard", "good", "easy")


def js_round(x):
    """Rundung wie JavaScript Math.round / Rust f32::round für positive Werte."""
    return math.floor(x + 0.5)


def round_to(x, decimals=8):
    f = 10 ** decimals
    return js_round(x * f) / f


def clamp(x, lo, hi):
    return min(max(x, lo), hi)


# ---------------------------------------------------------------- FSRS 6
class FSRS6:
    def __init__(self, w):
        self.w = list(w)
        self.decay = -self.w[20]
        self.factor = round_to(math.exp(math.log(0.9) / self.decay) - 1, 8)

    def forgetting_curve(self, t, s):
        return round_to((1 + self.factor * t / s) ** self.decay, 8)

    def init_difficulty(self, g):
        return round_to(self.w[4] - math.exp((g - 1) * self.w[5]) + 1, 8)

    def next_difficulty(self, d, g):
        delta = -self.w[6] * (g - 3)
        nd = d + round_to(delta * (10 - d) / 9, 8)
        rev = round_to(self.w[7] * self.init_difficulty(4) + (1 - self.w[7]) * nd, 8)
        return clamp(rev, 1, 10)

    def next_state(self, mem, t, g):
        w = self.w
        if mem is None:
            return {"stability": clamp(w[g - 1], S_MIN, S_MAX), "difficulty": clamp(self.init_difficulty(g), 1, 10)}
        d, s = mem["difficulty"], mem["stability"]
        if t == 0:
            sinc = s ** -w[19] * math.exp(w[17] * (g - 3 + w[18]))
            if g >= 2:
                sinc = max(sinc, 1)
            ns = round_to(clamp(s * sinc, S_MIN, S_MAX), 8)
        else:
            r = self.forgetting_curve(t, s)
            if g == 1:
                fail = round_to(clamp(w[11] * d ** -w[12] * ((s + 1) ** w[13] - 1) * math.exp((1 - r) * w[14]), S_MIN, S_MAX), 8)
                ns = clamp(round_to(s / math.exp(w[17] * w[18]), 8), S_MIN, fail)
            else:
                hp = w[15] if g == 2 else 1
                eb = w[16] if g == 4 else 1
                ns = round_to(clamp(s * (1 + math.exp(w[8]) * (11 - d) * s ** -w[9] * (math.exp((1 - r) * w[10]) - 1) * hp * eb), S_MIN, S_MAX), 8)
        return {"stability": ns, "difficulty": self.next_difficulty(d, g)}

    def raw_interval(self, s, retention):
        return s / self.factor * (retention ** (1 / self.decay) - 1)


_cache = {}


def fsrs_for(w):
    key = tuple(w)
    if key not in _cache:
        _cache[key] = FSRS6(w)
    return _cache[key]


def read_config(conf):
    p = conf.get("fsrsParams6") or []
    if len(p) != 21:
        p = DEFAULT_W
    new, rev, lapse = conf.get("new", {}), conf.get("rev", {}), conf.get("lapse", {})
    return {
        "params": p,
        "retention": conf.get("desiredRetention") or 0.9,
        "learn_steps": list(new.get("delays", [1, 10])),
        "relearn_steps": list(lapse.get("delays", [10])),
        "max_ivl": rev.get("maxIvl") or 36500,
        "new_per_day": new.get("perDay", 20),
        "reviews_per_day": rev.get("perDay", 200),
        "leech_fails": lapse.get("leechFails", 8),
        "initial_ease": (new.get("initialFactor") or 2500) / 1000,
        "allow_short_term": (p[17] > 0 and p[18] > 0) if len(p) >= 19 else True,
        "short_term_with_steps": bool(conf.get("shortTermWithSteps", False)),
    }


# ---------------------------------------------------------------- Streuung
def fuzz_delta(interval):
    if interval < 2.5:
        return 0.0
    return 1.0 + sum(f * max(min(interval, e) - s, 0.0) for s, e, f in FUZZ_RANGES)


def constrained_fuzz_bounds(interval, minimum, maximum):
    minimum = min(minimum, maximum)
    interval = clamp(interval, minimum, maximum)
    delta = fuzz_delta(interval)
    lower, upper = js_round(interval - delta), js_round(interval + delta)
    lower, upper = clamp(lower, minimum, maximum), clamp(upper, minimum, maximum)
    if upper == lower and upper > 2 and upper < maximum:
        upper = lower + 1
    return lower, upper


def with_review_fuzz(ff, interval, minimum, maximum):
    if ff is None:
        return clamp(js_round(interval), minimum, maximum)
    lower, upper = constrained_fuzz_bounds(interval, minimum, maximum)
    return math.floor(lower + ff * (1 + upper - lower))


def minimum_review_fuzz_interval(interval, previous, maximum):
    _, upper = constrained_fuzz_bounds(interval, 1, maximum)
    if js_round(interval) > previous:
        return previous + 1
    if previous <= upper:
        return previous
    return 0


# ---------------------------------------------------------------- Lernschritte
class Steps:
    def __init__(self, steps):
        self.steps = steps

    def _at(self, i):
        return int(self.steps[i] * 60) if 0 <= i < len(self.steps) else None

    def _index(self, remaining):
        n = len(self.steps)
        return min(max(n - (remaining % 1000), 0), max(n - 1, 0))

    @staticmethod
    def _round_days(s):
        return js_round(s / DAY) * DAY if s > DAY else s

    def again(self):
        return self._at(0)

    def hard(self, remaining):
        idx = self._index(remaining)
        cur = self._at(idx)
        if cur is None:
            cur = self._at(0)
        if cur is None:
            return None
        if idx != 0:
            return cur
        nxt = self._at(1)
        if nxt is not None:
            return self._round_days((cur + nxt) // 2)
        return self._round_days(min(cur * 3 // 2, cur + DAY))

    def good(self, remaining):
        return self._at(self._index(remaining) + 1)

    def current(self, remaining):
        v = self._at(self._index(remaining))
        return v or 0

    def remaining_for_good(self, remaining):
        return max(len(self.steps) - (self._index(remaining) + 1), 0)

    def remaining_for_failed(self):
        return len(self.steps)


# ---------------------------------------------------------------- nächste Zustände
def next_states(card, today, conf, ff=None):
    """card: dict mit type, ivl, left, lapses, memory, last_review_day."""
    f = fsrs_for(conf["params"])
    mem0 = card.get("memory")
    last = card.get("last_review_day")
    elapsed = max(0, today - last) if (mem0 and last is not None) else 0
    M = {g: f.next_state(mem0, elapsed if mem0 else 0, i + 1) for i, g in enumerate(GRADES)}
    I = {g: f.raw_interval(M[g]["stability"], conf["retention"]) for g in GRADES}
    lapses, mx = card.get("lapses", 0), conf["max_ivl"]

    def review(interval, minimum, memory, **extra):
        return {"kind": "review", "days": with_review_fuzz(ff, interval, minimum, mx),
                "range": constrained_fuzz_bounds(interval, minimum, mx), "memory": memory, "lapses": lapses, **extra}

    def graduate(interval, memory):
        return review(max(js_round(interval), 1), 1, memory)

    def short_term(steps):
        return conf["allow_short_term"] and (conf["short_term_with_steps"] or len(steps) == 0)

    def no_step(kind, steps, interval, memory, left):
        if short_term(steps) and interval < 0.5:
            out = {"kind": kind, "secs": int(interval * DAY), "left": left, "memory": memory, "lapses": lapses}
            if kind == "relearn":
                out["review_days"] = max(js_round(interval), 1)
            return out
        return graduate(interval, memory)

    def easy_after_good(memory):
        good_days = with_review_fuzz(ff, I["good"], 1, mx)
        g_lo, g_hi = constrained_fuzz_bounds(I["good"], 1, mx)
        easy_r = max(js_round(I["easy"]), 1)
        return {"kind": "review", "days": with_review_fuzz(ff, easy_r, good_days + 1, mx),
                "range": (constrained_fuzz_bounds(easy_r, g_lo + 1, mx)[0], constrained_fuzz_bounds(easy_r, g_hi + 1, mx)[1]),
                "memory": memory, "lapses": lapses}

    out = {}
    t = card["type"]
    if t in (TYPE_NEW, TYPE_LEARN):
        steps = conf["learn_steps"]; s = Steps(steps)
        remaining = len(steps) if t == TYPE_NEW else card.get("left", 0)
        a = s.again()
        out["again"] = {"kind": "learn", "secs": a, "left": s.remaining_for_failed(), "memory": M["again"], "lapses": lapses} if a is not None else no_step("learn", steps, I["again"], M["again"], s.remaining_for_failed())
        h = s.hard(remaining)
        out["hard"] = {"kind": "learn", "secs": h, "left": remaining, "memory": M["hard"], "lapses": lapses} if h is not None else no_step("learn", steps, I["hard"], M["hard"], remaining)
        g = s.good(remaining)
        out["good"] = {"kind": "learn", "secs": g, "left": s.remaining_for_good(remaining), "memory": M["good"], "lapses": lapses} if g is not None else no_step("learn", steps, I["good"], M["good"], remaining)
        out["easy"] = easy_after_good(M["easy"])
        return out
    if t == TYPE_RELEARN:
        steps = conf["relearn_steps"]; s = Steps(steps); remaining = card.get("left", 0)
        a = s.again()
        out["again"] = ({"kind": "relearn", "secs": a, "left": s.remaining_for_failed(), "memory": M["again"], "lapses": lapses, "review_days": max(js_round(I["again"]), 1)}
                        if a is not None else no_step("relearn", steps, I["again"], M["again"], s.remaining_for_failed()))
        h = s.hard(remaining)
        out["hard"] = ({"kind": "relearn", "secs": h, "left": remaining, "memory": M["hard"], "lapses": lapses, "review_days": card.get("ivl", 0)}
                       if h is not None else no_step("relearn", steps, I["hard"], M["hard"], remaining))
        g = s.good(remaining)
        out["good"] = ({"kind": "relearn", "secs": g, "left": s.remaining_for_good(remaining), "memory": M["good"], "lapses": lapses, "review_days": card.get("ivl", 0)}
                       if g is not None else no_step("relearn", steps, I["good"], M["good"], s.remaining_for_good(remaining)))
        out["easy"] = easy_after_good(M["easy"])
        return out
    # Wiederholung
    lapsed = lapses + 1
    rs = Steps(conf["relearn_steps"])
    if rs.again() is not None:
        out["again"] = {"kind": "relearn", "secs": rs.again(), "left": rs.remaining_for_failed(), "memory": M["again"], "lapses": lapsed, "review_days": max(js_round(I["again"]), 1)}
    elif short_term(conf["relearn_steps"]) and I["again"] < 0.5:
        out["again"] = {"kind": "relearn", "secs": int(I["again"] * DAY), "left": 0, "memory": M["again"], "lapses": lapsed, "review_days": max(js_round(I["again"]), 1)}
    else:  # ohne Wiederlernschritte: gerundet, ohne Streuung und Höchstgrenze (wie Anki)
        out["again"] = {"kind": "review", "days": max(js_round(I["again"]), 1), "memory": M["again"], "lapses": lapsed}
    prev = card.get("ivl", 0) or 0
    h_min = max(minimum_review_fuzz_interval(I["hard"], prev, mx), 1)
    out["hard"] = review(I["hard"], h_min, M["hard"])
    g_min = lambda hd: max(minimum_review_fuzz_interval(I["good"], prev, mx), hd + 1)
    out["good"] = review(I["good"], g_min(out["hard"]["days"]), M["good"])
    e_min = lambda gd: max(minimum_review_fuzz_interval(I["easy"], prev, mx), gd + 1)
    out["easy"] = review(I["easy"], e_min(out["good"]["days"]), M["easy"])
    out["good"]["range_after"] = lambda hd: constrained_fuzz_bounds(I["good"], g_min(hd), mx)
    out["easy"]["range_after"] = lambda gd: constrained_fuzz_bounds(I["easy"], e_min(gd), mx)
    return out


def _f32(x):
    import struct
    return struct.unpack("f", struct.pack("f", x))[0]


def _revlog_factor(d):
    """Wie Anki in 32-Bit-Gleitkomma: ((d - 1) / 9 + 0.1) * 1000, gerundet."""
    d = _f32(d)
    v = _f32(_f32(_f32(d - 1) / 9) + _f32(0.1))
    return js_round(_f32(v * 1000))


def elapsed_days(last_review_secs, next_day_at):
    if last_review_secs is None:
        return None
    return max(0, next_day_at - last_review_secs) // DAY


def answer(card, rating, today, next_day_at, now, conf, ff=None, learn_ff=0.0, force_days=None):
    """Wendet eine Bewertung an. Gibt (neue Karte, Verlaufseintrag, Zustand) zurück."""
    key = GRADES[rating - 1]
    el = elapsed_days(card.get("last_review"), next_day_at)
    st = next_states({**card, "last_review_day": None if el is None else today - el}, today, conf, ff)[key]
    if force_days is not None and st["kind"] == "review":
        st = {**st, "days": force_days}
    until_rollover = max(0, next_day_at - now)

    def as_kind(secs):
        return ("days", (secs - until_rollover) // DAY + 1) if secs >= until_rollover else ("secs", secs)

    def log_ivl(k):
        return -k[1] if k[0] == "secs" else k[1]

    t = card["type"]
    ef = (card.get("factor") or 0) / 1000
    n = {**card, "reps": card.get("reps", 0) + 1, "lapses": st["lapses"], "memory": st["memory"], "last_review": now}
    if t == TYPE_REVIEW:
        last_ivl = card.get("ivl", 0)
    elif t == TYPE_LEARN:
        last_ivl = log_ivl(as_kind(Steps(conf["learn_steps"]).current(card.get("left", 0))))
    elif t == TYPE_RELEARN:
        last_ivl = log_ivl(as_kind(Steps(conf["relearn_steps"]).current(card.get("left", 0))))
    else:
        last_ivl = 0
    if st["kind"] == "review":
        n.update(type=TYPE_REVIEW, queue=Q_REVIEW, ivl=st["days"], due=today + st["days"], left=0)
        if t == TYPE_REVIEW:
            n["factor"] = js_round(max(ef + {"again": -0.2, "hard": -0.15, "good": 0, "easy": 0.15}[key], 1.3) * 1000)
        elif t != TYPE_RELEARN:
            n["factor"] = js_round(conf["initial_ease"] * 1000)
        ivl_log = st["days"]
    else:
        n.update(type=TYPE_RELEARN if st["kind"] == "relearn" else TYPE_LEARN, left=st["left"])
        if st["kind"] == "relearn":
            n["ivl"] = st["review_days"]
            if t == TYPE_REVIEW:
                n["factor"] = js_round(max(ef - 0.2, 1.3) * 1000)
        k = as_kind(st["secs"])
        if k[0] == "secs":
            secs = k[1]
            upper = secs + math.floor(min(secs * 0.25, 300))
            n["queue"] = Q_LEARN
            n["due"] = now + (secs + math.floor(learn_ff * (upper - secs)) if upper > secs else secs)
            ivl_log = -secs
        else:
            n["queue"], n["due"], ivl_log = Q_DAY_LEARN, today + k[1], k[1]
    log = {"ease": rating, "ivl": ivl_log, "last_ivl": last_ivl,
           "factor": _revlog_factor(n["memory"]["difficulty"]),
           "type": 1 if t == TYPE_REVIEW else 2 if t == TYPE_RELEARN else 0}
    return n, log, st


def leech_threshold_met(lapses, threshold):
    """Wie Anki: beim Schwellenwert und danach alle halben Schwellenwerte."""
    if threshold > 0:
        half = max(math.ceil(threshold / 2), 1)
        return lapses >= threshold and (lapses - threshold) % half == 0
    return False
