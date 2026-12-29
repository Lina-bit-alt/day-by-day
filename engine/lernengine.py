"""Day by Day – eigene Lern-Engine (Mac). Ersetzt die Anki-Bibliothek beim Lernen.

Gleiche Schnittstelle wie Engine in server.py, damit die Oberfläche
unverändert bleibt. Daten liegen in <Datenordner>/lernstand/lernstand.sqlite3
und <Datenordner>/lernstand/medien. Planung: lernkern.py, Darstellung:
lernrender.py. Für .apkg-Import/-Export und die FSRS-Optimierung wird die
Anki-Bibliothek nur noch als Umwandler/Rechenwerk benutzt (anki_bruecke.py).
"""
import base64, csv, fcntl, hashlib, html, io, json, math, os, random, re, secrets, shutil, sqlite3, tempfile, time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, unquote

import lernkern as K
import lernrender as R

STOCK = json.loads((Path(__file__).with_name("stock_notetypes.json")).read_text(encoding="utf-8"))
MEDIA = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "avif", "svg", "mp3", "m4a", "wav", "ogg", "oga", "opus", "flac", "aac", "mp4", "webm", "mov", "m4v"}
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif", ".svg"}
LEARN_AHEAD = 1200
VERSION = "Day by Day Lern-Engine 1"


def now_ms():
    return int(time.time() * 1000)


def fmt_span(secs, learning):
    """Beschriftung unter den Bewertungsknöpfen wie Anki (timespan.rs), z. B. <10m, 9d, 1.2mo."""
    if secs == 0:
        return "Ende"
    month, year = 365 * 86400 / 12, 365 * 86400
    if secs < 60:
        v, u = secs, "s"
    elif secs < 3600:
        v, u = secs / 60, "m"
    elif secs < 86400:
        v, u = secs / 3600, "h"
    elif secs < month:
        v, u = secs / 86400, "d"
    elif secs < year:
        v, u = secs / month, "mo"
    else:
        v, u = secs / year, "y"
    v = math.floor(v + 0.5) if u in ("s", "m", "d") else math.floor(v * 10 + 0.5) / 10
    txt = ("%.1f" % v).rstrip("0").rstrip(".") if isinstance(v, float) else str(v)
    out = "\u2068%s\u2069%s" % (txt, u)
    return ("<" + out) if learning and secs < LEARN_AHEAD else out


class Store:
    """Zugriff auf lernstand.sqlite3. Stapel, Optionen und Notiztypen bleiben im Speicher."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.db = sqlite3.connect(folder / "lernstand.sqlite3", isolation_level=None, check_same_thread=False)
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=full")
        self.media_dir = folder / "medien"
        self.media_dir.mkdir(exist_ok=True)
        self.reload()

    def reload(self):
        q = self.db.execute
        self.meta = dict(q("select key,value from meta"))
        self.decks = {r[0]: json.loads(r[1]) for r in q("select id,extra from decks")}
        self.confs = {r[0]: json.loads(r[1]) for r in q("select id,config from deck_configs")}
        self.models = {r[0]: json.loads(r[1]) for r in q("select id,extra from notetypes")}
        for mid, m in self.models.items():
            self._normalize(m)
        for mid, m in self.models.items():  # ältere Übernahme: Felder/Vorlagen aus Spalten ergänzen
            if "flds" not in m:
                row = q("select fields,templates,css from notetypes where id=?", (mid,)).fetchone()
                m["flds"] = [{"name": n, "ord": i} for i, n in enumerate(json.loads(row[0]))]
                m["tmpls"] = json.loads(row[1]); m["css"] = row[2]

    @staticmethod
    def _normalize(m):
        for i, f in enumerate(m.get("flds", [])):
            f["ord"] = i
        for i, t in enumerate(m.get("tmpls", [])):
            t["ord"] = i
        return m

    def set_meta(self, key, value):
        self.db.execute("insert or replace into meta values(?,?)", (key, str(value)))
        self.meta[key] = str(value)

    def new_id(self, table):
        mx = self.db.execute(f"select coalesce(max(id),0) from {table}").fetchone()[0]
        return max(now_ms(), mx + 1)

    def save_deck(self, d):
        self.db.execute("insert or replace into decks values(?,?,?,?,?)", (d["id"], d["name"], d.get("conf"), "filtered" if d.get("dyn") else "normal", json.dumps(d, ensure_ascii=False)))
        self.decks[d["id"]] = d

    def save_conf(self, c):
        self.db.execute("insert or replace into deck_configs values(?,?,?)", (c["id"], c["name"], json.dumps(c, ensure_ascii=False)))
        self.confs[c["id"]] = c

    def save_model(self, m):
        self._normalize(m)
        self.db.execute("insert or replace into notetypes values(?,?,?,?,?,?,?)", (m["id"], m["name"], "cloze" if m.get("type") == 1 else "standard", m.get("css", ""),
                        json.dumps([f["name"] for f in m["flds"]], ensure_ascii=False), json.dumps(m["tmpls"], ensure_ascii=False), json.dumps(m, ensure_ascii=False)))
        self.models[m["id"]] = m


CARD_COLS = "id,note_id,deck_id,ord,type,queue,due,ivl,factor,reps,lapses,left,odue,odid,flags,mod,data"


def card_from_row(r):
    c = dict(zip(CARD_COLS.split(","), r))
    d = json.loads(c["data"] or "{}")
    c["data"] = d
    c["memory"] = {"stability": d["s"], "difficulty": d["d"]} if "s" in d and "d" in d else None
    c["last_review"] = d.get("lrt")
    return c


def create_empty_store(path: Path):
    """Neue, leere Lern-Datenbank (Neuinstallation ohne bisherige Anki-Sammlung)."""
    from export_anki import SCHEMA
    folder = path / "lernstand"; folder.mkdir(parents=True, exist_ok=True)
    target = folder / "lernstand.sqlite3"
    if target.exists():
        return
    tmp = folder / "lernstand.sqlite3.neu"
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    rollover = 4
    now = datetime.now()
    nxt = datetime.combine((now - timedelta(hours=rollover)).date() + timedelta(days=1), datetime.min.time()) + timedelta(hours=rollover)
    meta = {"format": "daybyday-lernstand-1", "source": "neu", "exported_at": str(int(time.time())), "crt": str(int(time.time())), "rollover": str(rollover),
            "today": "0", "next_day_at": str(int(nxt.timestamp())), "next_pos": "1", "fsrs": "true"}
    db.executemany("insert into meta values(?,?)", meta.items())
    conf = dict(STOCK["_deck_config"]); conf["id"] = 1
    db.execute("insert into deck_configs values(?,?,?)", (1, conf["name"], json.dumps(conf, ensure_ascii=False)))
    deck = dict(STOCK["_default_deck"]); deck["id"] = 1
    db.execute("insert into decks values(?,?,?,?,?)", (1, deck["name"], 1, "normal", json.dumps(deck, ensure_ascii=False)))
    db.commit(); db.close()
    tmp.replace(target)


class LernEngine:
    """Gleiche öffentliche Methoden und Antworten wie server.Engine."""

    def __init__(self, path: Path):
        path.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = (path / ".day-by-day-engine.lock").open("a+")
        try:
            fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Day by Day läuft bereits. Bitte das bestehende Fenster verwenden.")
        folder = path / "lernstand"
        if not (folder / "lernstand.sqlite3").exists():
            raise RuntimeError("Noch keine eigene Lern-Datenbank vorhanden.")
        self.store = Store(folder)
        self.deck = None; self.pending = None; self.session_id = None; self.answers = 0; self.answered = []
        self.media_token = secrets.token_urlsafe(24)
        self.rng = random.Random()
        self.col = self  # Verträglichkeit: server.py fragt engine.col.media.dir() und engine.col.close()
        self.media = self

    # ------------------------------------------------ Verträglichkeit
    def dir(self):
        return str(self.store.media_dir)

    def close(self):
        try:
            self.store.db.execute("pragma wal_checkpoint(truncate)")
            self.store.db.close()
        except Exception:
            pass

    def reopen(self):
        self.store = Store(self.store.folder)

    # ------------------------------------------------ Zeit (Tageswechsel wie Anki, Uhrzeit aus der Übernahme)
    def _rollover(self):
        return int(self.store.meta.get("rollover", 4))

    def _day_key(self, ts):
        return (datetime.fromtimestamp(ts) - timedelta(hours=self._rollover())).date()

    def timing(self, now=None):
        now = int(now if now is not None else time.time())
        m = self.store.meta
        anchor_today, anchor_next = int(m["today"]), int(m["next_day_at"])
        key = self._day_key(now)
        today = anchor_today + (key - self._day_key(anchor_next - 1)).days
        nxt = datetime.combine(key + timedelta(days=1), datetime.min.time()) + timedelta(hours=self._rollover())
        return today, int(nxt.timestamp()), now

    # ------------------------------------------------ Hilfen
    def exists(self, did):
        d = self.store.decks.get(int(did))
        if not d:
            raise ValueError("Stapel nicht gefunden.")
        return d

    def deck_id_for_name(self, name, create=False):
        for d in self.store.decks.values():
            if d["name"].casefold() == name.casefold():
                return d["id"]
        if not create:
            return None
        parent = name.rpartition("::")[0]
        if parent:
            self.deck_id_for_name(parent, create=True)
        base = dict(STOCK["_default_deck"])
        did = max(now_ms(), max(self.store.decks) + 1 if self.store.decks else 0)
        base.update(id=did, name=name, conf=1, desc="", newToday=[0, 0], revToday=[0, 0], lrnToday=[0, 0], timeToday=[0, 0])
        if 1 not in self.store.confs:
            c = dict(STOCK["_deck_config"]); c["id"] = 1; self.store.save_conf(c)
        self.store.save_deck(base)
        return did

    def subtree(self, did):
        name = self.exists(did)["name"]
        return [d["id"] for d in self.store.decks.values() if d["name"] == name or d["name"].startswith(name + "::")]

    def conf_for_deck(self, did):
        d = self.store.decks.get(did) or {}
        c = self.store.confs.get(d.get("conf") or 1) or self.store.confs.get(1) or STOCK["_deck_config"]
        conf = K.read_config(c)
        if d.get("desiredRetention"):
            conf["retention"] = d["desiredRetention"]
        if d.get("newLimit") is not None:
            conf["new_per_day"] = d["newLimit"]
        return conf

    def valid_media_name(self, name):
        return bool(name and Path(name).name == name and name not in {".", ".."} and "/" not in name and "\\" not in name and "\x00" not in name
                    and Path(name).suffix.lower().lstrip(".") in MEDIA and not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", name))

    def media_url(self, name):
        name = str(name)
        for candidate in dict.fromkeys((name, unquote(name))):
            if self.valid_media_name(candidate) and (self.store.media_dir / candidate).is_file():
                return f"/media/{self.media_token}/{quote(candidate, safe='')}"
        return ""

    def write_media(self, name, raw):
        name = Path(name).name
        target = self.store.media_dir / name
        if target.exists() and target.read_bytes() != raw:
            stem, suf = os.path.splitext(name)
            name = f"{stem}-{hashlib.sha1(raw).hexdigest()}{suf}"
            target = self.store.media_dir / name
        if not target.exists():
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(raw); tmp.replace(target)
        return name

    sanitizer_cls = None  # wird von server.py gesetzt (SafeCard)

    def sanitize(self, raw):
        cls = self.sanitizer_cls
        if cls is None:
            from server import SafeCard as cls
        p = cls(self.media_url); p.feed(raw); p.close()
        return "".join(p.out)

    def field_html(self, raw):
        def sound(m):
            name = m[1]
            if not self.media_url(name):
                return ""
            tag = "video" if Path(name).suffix.lower() in {".mp4", ".webm", ".mov", ".m4v"} else "audio"
            return f'<{tag} src="{html.escape(name, quote=True)}"></{tag}>'
        return self.sanitize(re.sub(r"\[sound:([^\]]+)\]", sound, str(raw), flags=re.I))

    def clean_html(self, raw, card=None, answer=False):
        def sound(m):
            name = m[1]
            if not self.media_url(name):
                return ""
            tag = "video" if Path(name).suffix.lower() in {".mp4", ".webm", ".mov", ".m4v"} else "audio"
            return f'<{tag} src="{html.escape(name, quote=True)}"></{tag}>'
        raw = re.sub(r"\[sound:([^\]]+)\]", sound, str(raw))
        raw = re.sub(r"\[\[type:[\s\S]*?\]\]", "", raw)
        return self.sanitize(raw)

    def note(self, nid):
        r = self.store.db.execute("select id,guid,notetype_id,mod,tags,fields from notes where id=?", (int(nid),)).fetchone()
        if not r:
            raise ValueError("Notiz nicht gefunden.")
        m = self.store.models[r[2]]
        vals = json.loads(r[5])
        names = [f["name"] for f in m["flds"]]
        vals = (vals + [""] * len(names))[:len(names)]
        return {"id": r[0], "guid": r[1], "mid": r[2], "mod": r[3], "tags": r[4].split(), "fields": dict(zip(names, vals)), "model": m}

    def card(self, cid):
        r = self.store.db.execute(f"select {CARD_COLS} from cards where id=?", (int(cid),)).fetchone()
        if not r:
            raise ValueError("Karte nicht gefunden.")
        return card_from_row(r)

    def save_card(self, c):
        d = dict(c["data"])
        if c.get("memory"):
            d["s"] = round(c["memory"]["stability"], 4); d["d"] = round(c["memory"]["difficulty"], 3)
        if c.get("last_review") is not None:
            d["lrt"] = int(c["last_review"])
        vals = [c["id"], c["note_id"], c["deck_id"], c["ord"], c["type"], c["queue"], c["due"], c["ivl"], c.get("factor") or 0, c["reps"], c["lapses"], c["left"],
                c.get("odue", 0), c.get("odid", 0), c.get("flags", 0), int(time.time()), json.dumps(d)]
        self.store.db.execute(f"insert or replace into cards({CARD_COLS}) values({','.join('?' * 17)})", vals)

    def render(self, c, note=None):
        note = note or self.note(c["note_id"])
        deck = self.store.decks.get(c.get("odid") or c["deck_id"], {}).get("name", "")
        return R.render_card(note["model"], note["fields"], c["ord"], deck, " ".join(note["tags"]))

    # ------------------------------------------------ Zählen und Tagesauswahl
    def _today_counts(self, today, next_day_at):
        start_ms = (next_day_at - 86400) * 1000
        new_today, rev_today = {}, {}
        rows = self.store.db.execute(
            "select r.card_id, c.deck_id, r.type, r.last_ivl, (select min(id) from revlog r2 where r2.card_id=r.card_id) from revlog r join cards c on c.id=r.card_id where r.id>=?", (start_ms,))
        seen = set()
        for cid, did, typ, last_ivl, first in rows:
            if first >= start_ms and cid not in seen and typ == 0:
                seen.add(cid); new_today[did] = new_today.get(did, 0) + 1
            elif typ == 1:
                rev_today[did] = rev_today.get(did, 0) + 1
        return new_today, rev_today

    def _own_counts(self, today, next_day_at, now):
        """Zahlen je Stapel (nur eigene Karten): neu (im Limit), Lernphase, Wiederholen, gesamt."""
        q = self.store.db.execute
        new_today, _ = self._today_counts(today, next_day_at)
        counts = {did: {"new": 0, "learning": 0, "review": 0, "total": 0} for did in self.store.decks}
        for did, n in q("select deck_id,count() from cards group by deck_id"):
            counts.setdefault(did, {"new": 0, "learning": 0, "review": 0, "total": 0})["total"] = n
        for did, n in q("select deck_id,count() from cards where queue=0 group by deck_id"):
            lim = max(0, self.conf_for_deck(did)["new_per_day"] - new_today.get(did, 0))
            counts.setdefault(did, {"new": 0, "learning": 0, "review": 0, "total": 0})["new"] = min(n, lim)
        for did, n in q("select deck_id,count() from cards where (queue=1 and due<?) or (queue=3 and due<=?) group by deck_id", (next_day_at, today)):
            counts.setdefault(did, {"new": 0, "learning": 0, "review": 0, "total": 0})["learning"] = n
        for did, n in q("select deck_id,count() from cards where queue=2 and due<=? group by deck_id", (today,)):
            counts.setdefault(did, {"new": 0, "learning": 0, "review": 0, "total": 0})["review"] = n
        return counts

    def _summed(self, counts):
        out = {}
        names = {did: d["name"] for did, d in self.store.decks.items()}
        for did, name in names.items():
            s = {"new": 0, "learning": 0, "review": 0, "total": 0}
            for other, oname in names.items():
                if oname == name or oname.startswith(name + "::"):
                    for k in s:
                        s[k] += counts.get(other, {}).get(k, 0)
            out[did] = s
        return out

    def deck_list(self):
        today, nda, now = self.timing()
        self._unbury(today)
        summed = self._summed(self._own_counts(today, nda, now))
        out = []
        for d in sorted(self.store.decks.values(), key=lambda d: d["name"].casefold()):
            if d["id"] == 1 and summed[1]["total"] == 0 and len(self.store.decks) > 1:
                continue
            c = summed[d["id"]]
            out.append({"id": str(d["id"]), "name": d["name"], "new": c["new"], "learning": c["learning"], "review": c["review"], "total": c["total"],
                        "uncapped": c["review"], "review_due": c["review"]})
        result = {"decks": out, "version": VERSION, "fsrs": True, "database": str(self.path), "active_deck": str(self.deck["id"]) if self.deck else None, "engine": "eigen"}
        report = self.store.folder / "uebernahme.json"
        if report.exists() and not self.store.meta.get("uebernahme_gezeigt"):
            try:
                result["migration_report"] = json.loads(report.read_text(encoding="utf-8"))
            except ValueError:
                pass
            self.store.set_meta("uebernahme_gezeigt", int(time.time()))
        result["today"] = self.today_stats()
        return result

    def _unbury(self, today):
        if int(self.store.meta.get("unburied_day", -1)) < today:
            self.store.db.execute("update cards set queue=type where queue in (-2,-3)")
            self.store.db.execute("update cards set queue=3 where queue=1 and type in (1,3) and due<1000000000")
            self.store.set_meta("unburied_day", today)

    def _queue(self, scope, today, nda, now):
        """Reihenfolge wie Ankis Standard: fällige Lernschritte, dann Wiederholungen mit eingestreuten neuen Karten."""
        q = self.store.db.execute
        ph = ",".join("?" * len(scope))
        learn_now = [r[0] for r in q(f"select id from cards where deck_id in ({ph}) and queue=1 and due<=? order by due, id", (*scope, now))]
        learn_ahead = [r[0] for r in q(f"select id from cards where deck_id in ({ph}) and queue=1 and due>? and due<=? order by due, id", (*scope, now, now + LEARN_AHEAD))]
        rnd = random.Random(today)
        reviews = list(q(f"select id,due from cards where deck_id in ({ph}) and ((queue=2 and due<=?) or (queue=3 and due<=?))", (*scope, today, today)))
        rnd.shuffle(reviews); reviews.sort(key=lambda r: r[1]); reviews = [r[0] for r in reviews]
        new_today, _ = self._today_counts(today, nda)
        news = []
        for did in sorted(scope, key=lambda x: self.store.decks[x]["name"].casefold()):
            lim = max(0, self.conf_for_deck(did)["new_per_day"] - new_today.get(did, 0))
            if lim:
                news += [r[0] for r in q("select id from cards where deck_id=? and queue=0 order by due, ord, id limit ?", (did, lim))]
        main = []
        if news and reviews:
            step = (len(reviews) + len(news)) / len(news)
            ni = ri = 0
            for i in range(len(reviews) + len(news)):
                if ni < len(news) and i >= int(ni * step + step / 2 - 0.5):
                    main.append(news[ni]); ni += 1
                elif ri < len(reviews):
                    main.append(reviews[ri]); ri += 1
                else:
                    main.append(news[ni]); ni += 1
        else:
            main = reviews + news
        return learn_now, main, learn_ahead, {"new": len(news), "review": sum(1 for _ in reviews)}

    def _scope_counts(self, scope, today, nda, now):
        own = self._own_counts(today, nda, now)
        out = {"new": 0, "learning": 0, "review": 0}
        for did in scope:
            for k in out:
                out[k] += own.get(did, {}).get(k, 0)
        return out

    # ------------------------------------------------ Lernsitzung
    def start(self, did, extra=()):
        """Lernsitzung für einen Stapel – optional zusammen mit weiteren Stapeln (z. B. aus einem Lernblock)."""
        d = self.exists(did)
        more = []
        for x in list(extra or [])[:20]:
            e = self.exists(x)
            if e["id"] != d["id"] and e["id"] not in [m["id"] for m in more]:
                more.append(e)
        self.extra_decks = more
        self.deck = d if not more else {**d, "name": " + ".join([d["name"]] + [m["name"] for m in more])}
        self.pending = None; self.session_id = secrets.token_urlsafe(20); self.answers = 0; self.answered = []
        return self.next()

    def today_stats(self, next_day_at=None):
        """Lernzeit und Antworten des heutigen Lerntags (alle Stapel, Tageswechsel wie in Anki)."""
        if next_day_at is None:
            next_day_at = self.timing()[1]
        start = (next_day_at - 86400) * 1000
        n, ms = self.store.db.execute("select count(*), coalesce(sum(time),0) from revlog where id>=? and type<4", (start,)).fetchone()
        return {"cards": int(n), "ms": int(ms)}

    def session_scope(self):
        scope = list(self.subtree(self.deck["id"]))
        for m in getattr(self, "extra_decks", []) or []:
            for x in self.subtree(m["id"]):
                if x not in scope:
                    scope.append(x)
        return scope

    def next(self, prefer=None):
        if self.deck is None:
            raise ValueError("Bitte zuerst einen Stapel öffnen.")
        if self.pending is not None:
            return self.pending[3]
        today, nda, now = self.timing()
        self._unbury(today)
        scope = self.session_scope()
        learn_now, main, ahead, _ = self._queue(scope, today, nda, now)
        order = learn_now + main + ahead
        counts = self._scope_counts(scope, today, nda, now)
        if not order:
            waiting = self.store.db.execute(f"select min(due) from cards where deck_id in ({','.join('?' * len(scope))}) and queue=1 and due<?", (*scope, nda)).fetchone()[0]
            status = "review_open" if counts["review"] else "waiting" if waiting else "new_open" if counts["new"] else "complete"
            if counts["review"] or counts["new"]:
                status = "complete" if not waiting else "waiting"
            return {"status": status, "deck": self.deck["name"], "deck_id": str(self.deck["id"]), "counts": counts,
                    "wait_seconds": max(0, int(waiting - now)) if waiting else 0, "new_limit_reached": False, "buried": False, "answers": self.answers, "can_undo": bool(self.answered),
                    "today": self.today_stats(nda)}
        cid = int(prefer) if prefer and int(prefer) in order else order[0]
        c = self.card(cid)
        note = self.note(c["note_id"])
        conf = self.conf_for_deck(c.get("odid") or c["deck_id"])
        el = K.elapsed_days(c["last_review"], nda)
        states = K.next_states({**c, "last_review_day": None if el is None else today - el}, today, conf)
        labels = []
        for g in K.GRADES:
            st = states[g]
            labels.append(fmt_span(st["secs"], True) if st["kind"] in ("learn", "relearn") else fmt_span(st["days"] * 86400, False))
        q, a = self.render(c, note)
        tm = note["model"]["tmpls"][0 if note["model"].get("type") == 1 else c["ord"]]
        fields = note["fields"]
        references = set()
        for value in fields.values():
            for m in re.finditer(r"""(?:src\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))|\[sound:([^\]]+)\])""", value, re.I):
                references.add(html.unescape(next(x for x in m.groups() if x is not None)))
        kind = "new" if c["queue"] == 0 else "learning" if c["queue"] in (1, 3) else "review"
        token = secrets.token_urlsafe(24)
        data = {"status": "card", "token": token, "session": self.session_id, "deck": self.deck["name"], "deck_id": str(self.deck["id"]), "counts": counts,
                "answers": self.answers, "kind": kind, "can_undo": bool(self.answered), "today": self.today_stats(nda),
                "card": {"id": str(c["id"]), "note_id": str(note["id"]), "deck_id": str(c.get("odid") or c["deck_id"]), "ordinal": int(c["ord"]), "type": note["model"]["name"], "fields": fields, "qfmt": tm.get("qfmt", ""),
                         "question": self.clean_html(q), "answer": self.clean_html(a, answer=True), "intervals": labels,
                         "typed": R.typed_expected(note["model"], fields, c["ord"]) is not None,
                         "scripted": bool(re.search(r"<script\b|\son[a-z]+\s*=", q + " " + a, flags=re.I)),
                         "field_html": {k: self.field_html(v) for k, v in fields.items()},
                         "media": {n: self.media_url(n) for n in references if self.media_url(n)}}}
        self.pending = (token, c, now, data)
        return data

    def compare_typed(self, token, provided):
        if not self.pending or not secrets.compare_digest(str(token), self.pending[0]):
            raise ValueError("Diese Karte ist nicht mehr aktuell.")
        c = self.pending[1]; note = self.note(c["note_id"])
        expected = R.typed_expected(note["model"], note["fields"], c["ord"])
        if expected is None:
            raise ValueError("Diese Karte hat keine Eingabeantwort.")
        provided = str(provided)
        if len(provided) > 100000:
            raise ValueError("Antwort zu lang.")
        return {"expected": expected, "provided": provided, "diff": self.field_html(R.compare_answer(expected, provided))}

    def answer(self, token, rating):
        if not self.pending or not secrets.compare_digest(str(token), self.pending[0]):
            raise ValueError("Diese Karte wurde bereits bewertet oder die Sitzung wurde gewechselt.")
        if type(rating) is not int or rating not in range(1, 5):
            raise ValueError("Ungültige Bewertung.")
        _, c, shown_at, _ = self.pending
        self._apply_answer(c, rating, shown_at)
        self.pending = None; self.answers += 1
        try:
            return self.next()
        except Exception as exc:
            return {"status": "card_error", "deck": self.deck["name"], "deck_id": str(self.deck["id"]), "answers": self.answers,
                    "counts": {"new": 0, "learning": 0, "review": 0}, "message": "Bewertung gespeichert. Nächste Karte konnte nicht geladen werden: " + str(exc)}

    def _apply_answer(self, c, rating, shown_at, now=None):
        today, nda, now = self.timing(now)
        conf = self.conf_for_deck(c.get("odid") or c["deck_id"])
        before = dict(c); before["data"] = dict(c["data"])
        n, log, st = K.answer(c, rating, today, nda, now, conf, ff=self.rng.random(), learn_ff=self.rng.random())
        n["data"] = dict(c["data"]); n["data"]["dr"] = conf["retention"]; n["data"]["decay"] = conf["params"][20]
        note_tags_changed = None
        if c["type"] == K.TYPE_REVIEW and rating == 1 and K.leech_threshold_met(n["lapses"], conf["leech_fails"]):
            note = self.note(c["note_id"])
            if "leech" not in [t.lower() for t in note["tags"]]:
                note_tags_changed = (note["id"], " ".join(note["tags"]))
                self.store.db.execute("update notes set tags=?, mod=? where id=?", (" ".join(note["tags"] + ["leech"]), int(time.time()), note["id"]))
            if (self.store.confs.get(self.store.decks[c["deck_id"]].get("conf") or 1, {}).get("lapse", {}).get("leechAction", 1)) == 0:
                n["queue"] = K.Q_SUSPENDED
        db = self.store.db
        db.execute("begin")
        try:
            self.save_card(n)
            rid = max(now * 1000, db.execute("select coalesce(max(id),0) from revlog").fetchone()[0] + 1)
            taken = int(min(max(0, now - shown_at), 60) * 1000)
            db.execute("insert into revlog values(?,?,?,?,?,?,?,?)", (rid, c["id"], log["ease"], log["ivl"], log["last_ivl"], log["factor"], taken, log["type"]))
            db.execute("commit")
        except Exception:
            db.execute("rollback")
            raise
        self.answered.append((c["id"], before, rid, note_tags_changed))
        return n

    def undo_answer(self):
        if self.deck is None:
            raise ValueError("Bitte zuerst einen Stapel öffnen.")
        if not self.answered:
            raise ValueError("In dieser Lernrunde gibt es keine bewertete Karte zum Zurückgehen.")
        entry = self.answered.pop()
        db = self.store.db
        if len(entry) == 5:
            # zurückgestellte oder ausgesetzte Karte(n) wiederherstellen
            cid, befores, _, _, action = entry
            db.execute("begin")
            try:
                for b in befores:
                    self.save_card(b)
                db.execute("commit")
            except Exception:
                db.execute("rollback"); raise
            self.pending = None
            data = self.next(prefer=cid)
            if data.get("status") == "card" and str(data["card"]["id"]) == str(cid):
                data["undone"] = True
            data["undone_action"] = action
            return data
        cid, before, rid, tags = entry
        db.execute("begin")
        self.save_card(before)
        db.execute("delete from revlog where id=?", (rid,))
        if tags:
            db.execute("update notes set tags=? where id=?", (tags[1], tags[0]))
        db.execute("commit")
        self.pending = None; self.answers = max(0, self.answers - 1)
        data = self.next(prefer=cid)
        if data.get("status") == "card" and str(data["card"]["id"]) == str(cid):
            data["undone"] = True
        return data

    HOLD_MESSAGES = {"bury": "Karte für heute übersprungen.", "suspend": "Karte ausgesetzt – sie kommt erst wieder, wenn du sie in der Kartenverwaltung aktivierst.",
                     "suspend_note": "Notiz ausgesetzt – alle zugehörigen Karten pausieren, bis du sie wieder aktivierst."}

    def review_hold(self, token, action):
        """Aktuelle Karte während des Lernens zurückstellen (bis morgen) oder aussetzen; mit Rückgängig."""
        if not self.pending or not secrets.compare_digest(str(token), self.pending[0]):
            raise ValueError("Diese Karte ist nicht mehr aktuell.")
        if action not in self.HOLD_MESSAGES:
            raise ValueError("Unbekannte Aktion.")
        c = self.pending[1]
        db = self.store.db
        if action == "suspend_note":
            ids = [r[0] for r in db.execute("select id from cards where note_id=? and queue<>-1", (c["note_id"],))]
        else:
            ids = [c["id"]]
        befores = [self.card(i) for i in ids]
        db.execute("begin")
        try:
            db.execute("update cards set queue=?, mod=? where id in (%s)" % ",".join("?" * len(ids)), (-3 if action == "bury" else -1, int(time.time()), *ids))
            db.execute("commit")
        except Exception:
            db.execute("rollback"); raise
        self.answered.append((c["id"], befores, None, None, action))
        self.pending = None
        data = self.next()
        data["message"] = self.HOLD_MESSAGES[action]
        return data

    def pause(self):
        self.pending = None; self.deck = None; self.session_id = None; self.answered = []
        return self.deck_list()

    # ------------------------------------------------ Sicherung
    def backup(self):
        folder = self.path / "backups"; folder.mkdir(exist_ok=True)
        target = folder / ("lernstand-%s.sqlite3" % datetime.now().strftime("%Y-%m-%d-%H%M%S"))
        dst = sqlite3.connect(target)
        with dst:
            self.store.db.backup(dst)
        dst.close()
        old = sorted(folder.glob("lernstand-*.sqlite3"))
        for f in old[:-30]:
            f.unlink()
        return target

    # ------------------------------------------------ Stapel
    def create_deck(self, name):
        name = str(name).strip()
        if not name or len(name) > 240 or any(not part.strip() for part in name.split("::")):
            raise ValueError("Bitte einen gültigen Stapelnamen eingeben.")
        did = self.deck_id_for_name(name, create=True)
        return {**self.deck_list(), "created": str(did)}

    def _rename(self, did, target):
        old = self.store.decks[did]["name"]
        for d in list(self.store.decks.values()):
            if d["name"] == old or d["name"].startswith(old + "::"):
                d["name"] = target + d["name"][len(old):]
                self.store.save_deck(d)
        parent = target.rpartition("::")[0]
        if parent:
            self.deck_id_for_name(parent, create=True)

    def _merge_subtree(self, src, dest):
        tree = sorted([d for d in self.store.decks.values() if d["name"] == src or d["name"].startswith(src + "::")], key=lambda d: d["name"].count("::"))
        for d in tree:
            tid = self.deck_id_for_name(dest + d["name"][len(src):], create=True)
            self.store.db.execute("update cards set deck_id=? where deck_id=?", (tid, d["id"]))
            self.store.db.execute("update cards set odid=? where odid=?", (tid, d["id"]))
        if self.store.db.execute("select count() from cards where deck_id in (%s)" % ",".join(str(d["id"]) for d in tree)).fetchone()[0]:
            raise ValueError("Zusammenführen unvollständig – es wurde nichts gelöscht.")
        for d in tree:
            self.store.db.execute("delete from decks where id=?", (d["id"],)); self.store.decks.pop(d["id"], None)

    def rename_deck(self, did, name, parent=None, merge=False):
        if self.deck is not None:
            raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if not isinstance(name, str):
            raise ValueError("Bitte einen gültigen Stapelnamen eingeben.")
        leaf = name.strip()
        if not leaf or "::" in leaf or '"' in leaf or re.search(r"[\x00-\x1f\x7f]", leaf):
            raise ValueError("Bitte einen einzelnen Stapelnamen ohne ::, Anführungszeichen oder Steuerzeichen eingeben.")
        deck = self.exists(did); old = deck["name"]
        parent = old.rpartition("::")[0] if parent is None else parent
        if not isinstance(parent, str) or (parent and any(not p.strip() or '"' in p or re.search(r"[\x00-\x1f\x7f]", p) for p in parent.split("::"))):
            raise ValueError("Ungültiger übergeordneter Bereich.")
        if parent.casefold() == old.casefold() or parent.casefold().startswith(old.casefold() + "::"):
            raise ValueError("Ein Stapel kann nicht in sich selbst verschoben werden.")
        if int(deck["id"]) == 1 and parent:
            raise ValueError("Der Standardstapel kann nicht verschoben werden.")
        target = parent + "::" + leaf if parent else leaf
        if len(target) > 240:
            raise ValueError("Der Stapelpfad ist zu lang.")
        if old == target:
            return self.deck_list()
        affected = [d for d in self.store.decks.values() if d["name"] == old or d["name"].startswith(old + "::")]
        excluded = {d["id"] for d in affected}
        other = {d["name"].casefold(): d for d in self.store.decks.values() if d["id"] not in excluded}
        if merge is True and target.casefold() in other:
            existing = other[target.casefold()]
            self.backup(); self._merge_subtree(old, existing["name"])
            return {**self.deck_list(), "merged": str(existing["id"]), "message": "Stapel mit „%s“ zusammengeführt. Eine Sicherung wurde vorher erstellt." % existing["name"].split("::")[-1]}
        for d in affected:
            dest = target + d["name"][len(old):]
            if len(dest) > 240:
                raise ValueError("Der Pfad eines Unterstapels wird zu lang.")
            if dest.casefold() in other:
                raise ValueError("Ein Stapel mit diesem Namen oder Unterstapelpfad existiert bereits.")
        self._rename(deck["id"], target)
        return self.deck_list()

    def dissolve_deck(self, did, confirmed=False):
        if self.deck is not None:
            raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if confirmed is not True:
            raise ValueError("Das Auflösen muss ausdrücklich bestätigt werden.")
        deck = self.exists(did); did = deck["id"]; old = deck["name"]
        if did == 1:
            raise ValueError("Der Standardstapel kann nicht aufgelöst werden.")
        if not any(d["name"].startswith(old + "::") for d in self.store.decks.values()):
            raise ValueError("Dieser Stapel hat keine Unterstapel. Zum Entfernen bitte „Stapel löschen“ verwenden.")
        parent = old.rpartition("::")[0]
        self.backup()
        db = self.store.db; db.execute("begin")
        try:
            tmp = (parent + "::" if parent else "") + "__aufloesen_%d" % did
            self._rename(did, tmp)
            children = [d for d in list(self.store.decks.values()) if d["name"].startswith(tmp + "::") and "::" not in d["name"][len(tmp) + 2:]]
            moved = []
            for c in children:
                leaf = c["name"][len(tmp) + 2:]
                dest = (parent + "::" + leaf) if parent else leaf
                existing = {d["name"].casefold(): d for d in self.store.decks.values() if not (d["name"] == tmp or d["name"].startswith(tmp + "::"))}
                if dest.casefold() in existing:
                    self._merge_subtree(c["name"], existing[dest.casefold()]["name"])
                else:
                    self._rename(c["id"], dest)
                moved.append(leaf)
            own = [r[0] for r in db.execute("select id from cards where deck_id=?", (did,))]
            if own:
                target = self.deck_id_for_name(parent) if parent else self.deck_id_for_name(old, create=True)
                db.execute("update cards set deck_id=? where deck_id=?", (target, did))
            db.execute("delete from decks where id=?", (did,)); self.store.decks.pop(did, None)
            db.execute("commit")
        except Exception:
            db.execute("rollback"); self.store.reload(); raise
        msg = "„%s“ aufgelöst. %d Unterstapel eine Ebene nach oben verschoben" % (old.split("::")[-1], len(moved))
        if own:
            msg += ", %d eigene Karten in „%s“ übernommen" % (len(own), (parent or old).split("::")[-1])
        return {**self.deck_list(), "message": msg + ". Eine Sicherung wurde vorher erstellt."}

    def delete_deck(self, did, confirmed=False):
        if self.deck is not None:
            raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if confirmed is not True:
            raise ValueError("Löschen muss ausdrücklich bestätigt werden.")
        deck = self.exists(did)
        if deck["id"] == 1:
            raise ValueError("Der Standardstapel kann nicht gelöscht werden.")
        ids = self.subtree(deck["id"])
        self.backup()
        db = self.store.db; ph = ",".join("?" * len(ids))
        db.execute("begin")
        nids = [r[0] for r in db.execute(f"select distinct note_id from cards where deck_id in ({ph})", ids)]
        db.execute(f"delete from cards where deck_id in ({ph})", ids)
        for nid in nids:
            if not db.execute("select 1 from cards where note_id=? limit 1", (nid,)).fetchone():
                db.execute("delete from notes where id=?", (nid,))
        db.execute(f"delete from decks where id in ({ph})", ids)
        db.execute("commit")
        for i in ids:
            self.store.decks.pop(i, None)
        return {**self.deck_list(), "deleted": [str(i) for i in ids], "message": "Stapel gelöscht. Eine Sicherung wurde vorher erstellt."}

    def reset_deck(self, did, confirmed=False):
        if self.deck is not None:
            raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if confirmed is not True:
            raise ValueError("Das Zurücksetzen muss ausdrücklich bestätigt werden.")
        ids = self.subtree(self.exists(did)["id"]); ph = ",".join("?" * len(ids))
        cids = [r[0] for r in self.store.db.execute(f"select id from cards where deck_id in ({ph})", ids)]
        if not cids:
            return {**self.deck_list(), "reset": 0, "message": "Dieser Stapel enthält keine Karten."}
        self.backup()
        db = self.store.db; db.execute("begin")
        pos = int(self.store.meta.get("next_pos", 1))
        for cid in cids:
            c = self.card(cid)
            d = {k: v for k, v in c["data"].items() if k == "pos"}
            p = d.get("pos")
            if p is None:
                p = pos; pos += 1
            c.update(type=0, queue=0, due=p, ivl=0, factor=0, reps=0, lapses=0, left=0, odue=0, memory=None, last_review=None, data=d)
            vals = [c["id"], c["note_id"], c["deck_id"], c["ord"], 0, 0, p, 0, 0, 0, 0, 0, 0, c.get("odid", 0), c.get("flags", 0), int(time.time()), json.dumps(d)]
            db.execute(f"insert or replace into cards({CARD_COLS}) values({','.join('?' * 17)})", vals)
        self.store.set_meta("next_pos", pos)
        db.execute("commit")
        return {**self.deck_list(), "reset": len(cids), "message": "Lernfortschritt von %d Karten zurückgesetzt. Eine Sicherung wurde vorher erstellt." % len(cids)}

    # ------------------------------------------------ Karten und Notizen
    def history(self, card_id):
        rows = self.store.db.execute("select id,ease,ivl,last_ivl,time,type from revlog where card_id=? order by id desc limit 2000", (int(card_id),)).fetchall()
        return {"rows": [{"at": r[0], "rating": r[1], "interval": r[2], "previous": r[3], "milliseconds": r[4], "type": r[5]} for r in rows]}

    def card_list(self, did, query="", page=0, status="all"):
        """Stapelübersicht: Karten eines Stapels (mit Unterstapeln) durchsuchen und nach Status filtern."""
        d = self.exists(did)
        ids = self.subtree(d["id"]); ph = ",".join("?" * len(ids))
        query = str(query or "").strip()
        status = status if status in ("all", "new", "learn", "due", "review", "suspended") else "all"
        today = self.timing()[0]
        rows = self.store.db.execute(f"select c.id, c.note_id, c.deck_id, c.queue, c.due, n.fields, n.tags from cards c join notes n on n.id=c.note_id where c.deck_id in ({ph}) order by n.id, c.ord", ids).fetchall()
        def state_of(queue, due):
            if queue == -1: return "suspended"
            if queue in (-2, -3): return "buried"
            if queue == 0: return "new"
            if queue in (1, 3): return "learn"
            return "due" if due <= today else "review"
        counts = {"all": len(rows), "new": 0, "learn": 0, "due": 0, "review": 0, "suspended": 0}
        for r in rows:
            k = state_of(r[3], r[4])
            if k in counts: counts[k] += 1
        if status != "all":
            rows = [r for r in rows if state_of(r[3], r[4]) == status]
        if query:
            words = [w.casefold() for w in query.split()]
            def hit(r):
                text = (R.strip_html(" ".join(json.loads(r[5]))) + " " + r[6]).casefold()
                return all(w in text for w in words)
            rows = [r for r in rows if hit(r)]
        total = len(rows)
        page = max(0, min(int(page), max(0, (total - 1) // 50)))
        out = []
        for cid, nid, deck_id, queue, due, _, _ in rows[page * 50:(page + 1) * 50]:
            c = self.card(cid); note = self.note(nid)
            q, a = self.render(c, note)
            clean = lambda h: R.strip_html(re.sub(r"\[\[type:[^\]]+\]\]", "", re.sub(r"<style>[\s\S]*?</style>", "", h)))
            plain_q = clean(q)
            plain_a = clean(a)
            if plain_q and plain_a.startswith(plain_q):
                plain_a = plain_a[len(plain_q):].strip()
            st = state_of(queue, due)
            label = {"suspended": "Pausiert", "buried": "Ausgeblendet", "new": "Neu", "learn": "Lernschritt", "due": "Fällig", "review": "Geplant"}[st]
            due_days = (due - today) if c["type"] == 2 and queue in (2, -1, -2, -3) else None
            out.append({"id": str(cid), "note_id": str(nid), "deck": self.store.decks[deck_id]["name"], "question": plain_q[:600] or "Medienkarte",
                        "answer": plain_a[:300], "type": note["model"]["name"], "status": label, "state": st, "suspended": queue == -1,
                        "due_days": due_days, "interval": int(c["ivl"] or 0), "reps": int(c["reps"] or 0), "lapses": int(c["lapses"] or 0),
                        "tags": " ".join(note["tags"])})
        return {"deck_id": str(did), "deck": d["name"], "cards": out, "total": total, "page": page, "query": query, "status": status, "counts": counts}

    def card_preview(self, cid):
        """Beide Seiten einer Karte so, wie sie beim Lernen erscheinen (für die Stapelübersicht)."""
        c = self.card(cid); note = self.note(c["note_id"])
        q, a = self.render(c, note)
        today = self.timing()[0]
        due_days = (c["due"] - today) if c["type"] == 2 and c["queue"] in (2, -1, -2, -3) else None
        refs = set()
        for value in note["fields"].values():
            for m in re.finditer(r"""(?:src\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))|\[sound:([^\]]+)\])""", value, re.I):
                refs.add(html.unescape(next(x for x in m.groups() if x is not None)))
        return {"id": str(cid), "note_id": str(note["id"]), "deck": self.store.decks.get(c["deck_id"], {}).get("name", ""), "type": note["model"]["name"],
                "question": self.clean_html(q), "answer": self.clean_html(a, answer=True), "media": {n: self.media_url(n) for n in refs if self.media_url(n)},
                "due_days": due_days, "interval": int(c["ivl"] or 0), "reps": int(c["reps"] or 0), "lapses": int(c["lapses"] or 0),
                "suspended": c["queue"] == -1, "tags": " ".join(note["tags"])}

    def note_fields(self, cid):
        c = self.card(cid); note = self.note(c["note_id"])
        sib = self.store.db.execute("select count() from cards where note_id=?", (note["id"],)).fetchone()[0]
        return {"card_id": str(cid), "note_id": str(note["id"]), "type": note["model"]["name"], "fields": [{"name": k, "value": v} for k, v in note["fields"].items()],
                "tags": " ".join(note["tags"]), "siblings": sib}

    def _write_note_fields(self, nid, model, fields, tags):
        vals = [fields.get(f["name"], "") for f in model["flds"]]
        self.store.db.execute("update notes set fields=?, tags=?, mod=? where id=?", (json.dumps(vals, ensure_ascii=False), " ".join(tags), int(time.time()), nid))

    def edit_note(self, cid, fields, tags):
        if self.pending:
            raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")
        c = self.card(cid); note = self.note(c["note_id"])
        if not isinstance(fields, dict) or set(fields) != set(note["fields"]):
            raise ValueError("Die Notizfelder haben sich geändert. Bitte erneut öffnen.")
        for v in fields.values():
            if not isinstance(v, str) or len(v) > 1000000:
                raise ValueError("Ungültiges oder zu großes Notizfeld.")
        self._write_note_fields(note["id"], note["model"], fields, str(tags).split())
        self._generate_missing_cards(note["id"])
        return {"message": "Notiz gespeichert. Bestehende Kartentermine und Lernverläufe bleiben erhalten."}

    def _generate_missing_cards(self, nid, did=None):
        note = self.note(nid)
        have = {r[0]: r[1] for r in self.store.db.execute("select ord, deck_id from cards where note_id=?", (nid,))}
        did = did or (next(iter(have.values())) if have else 1)
        created = 0
        for o in R.card_ordinals(note["model"], note["fields"]):
            if o in have:
                continue
            pos = int(self.store.meta.get("next_pos", 1))
            cid = self.store.new_id("cards")
            tdid = did
            tm = note["model"]["tmpls"][0 if note["model"].get("type") == 1 else o]
            if tm.get("did"):
                tdid = tm["did"] if tm["did"] in self.store.decks else did
            vals = [cid, nid, tdid, o, 0, 0, pos, 0, 0, 0, 0, 0, 0, 0, 0, int(time.time()), json.dumps({"pos": pos})]
            self.store.db.execute(f"insert into cards({CARD_COLS}) values({','.join('?' * 17)})", vals)
            self.store.set_meta("next_pos", pos + 1)
            created += 1
        return created

    def add_note_raw(self, model, fields, tags, did):
        nid = self.store.new_id("notes")
        vals = [fields.get(f["name"], "") for f in model["flds"]]
        guid = base64.b64encode(secrets.token_bytes(8)).decode().rstrip("=")
        self.store.db.execute("insert into notes values(?,?,?,?,?,?)", (nid, guid, model["id"], int(time.time()), " ".join(tags), json.dumps(vals, ensure_ascii=False)))
        self._generate_missing_cards(nid, did)
        return nid

    def suspend_card(self, cid, suspend):
        if self.pending:
            raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")
        c = self.card(cid)
        if suspend:
            self.store.db.execute("update cards set queue=-1, mod=? where id=?", (int(time.time()), c["id"]))
        elif c["queue"] == -1:
            q = {0: 0, 1: 1, 2: 2, 3: 1}[c["type"]]
            if q == 1 and c["due"] < 1000000000:
                q = 3
            self.store.db.execute("update cards set queue=?, mod=? where id=?", (q, int(time.time()), c["id"]))
        return {"message": "Karte pausiert." if suspend else "Karte wieder aktiviert."}

    def stock_model(self, key):
        for m in self.store.models.values():
            if m.get("originalStockKind") == STOCK[key]["originalStockKind"] and [f["name"] for f in m["flds"]] == [f["name"] for f in STOCK[key]["flds"]] \
                    and all(a["qfmt"] == b["qfmt"] and a["afmt"] == b["afmt"] for a, b in zip(m["tmpls"], STOCK[key]["tmpls"])) and len(m["tmpls"]) == len(STOCK[key]["tmpls"]):
                return m
        m = json.loads(json.dumps(STOCK[key]))
        names = {x["name"] for x in self.store.models.values()}
        if m["name"] in names:
            m["name"] = "Day by Day · " + m["name"]
        m["id"] = self.store.new_id("notetypes"); m["mod"] = int(time.time())
        self.store.save_model(m)
        return m

    def mc_model(self):
        name = "Day by Day · Multiple Choice"
        for m in self.store.models.values():
            if m["name"].startswith(name) and [f["name"] for f in m["flds"]] == ["Question", "Options", "Correct", "Explanation"]:
                return m
        m = json.loads(json.dumps(STOCK["basic"]))
        m.update(id=self.store.new_id("notetypes"), name=name, originalStockKind=0, mod=int(time.time()))
        m["flds"] = [dict(STOCK["basic"]["flds"][0], name=n, ord=i) for i, n in enumerate(["Question", "Options", "Correct", "Explanation"])]
        m["tmpls"] = [dict(STOCK["basic"]["tmpls"][0], name="Multiple Choice", qfmt="{{Question}}<br>{{Options}}", afmt="{{FrontSide}}<hr>{{Correct}}<br>{{Explanation}}")]
        m["req"] = [[0, "any", [0, 1]]]
        self.store.save_model(m)
        return m

    def add_note(self, data):
        """Alter einfacher Weg (Vorschau-Editor); neue Karten entstehen sonst über den Editor."""
        from lerneditor import add_simple_note
        return add_simple_note(self, data)

    # ------------------------------------------------ Einstellungen
    def config(self, did, retention=None, new_limit=None, optimize=False):
        d = self.exists(did)
        conf_raw = self.store.confs.get(d.get("conf") or 1) or STOCK["_deck_config"]

        def current():
            dd = self.store.decks[d["id"]]; c = self.store.confs.get(dd.get("conf") or 1) or conf_raw
            return {"retention": round(float(dd.get("desiredRetention") or c.get("desiredRetention", .9)), 6),
                    "new_limit": int(dd["newLimit"] if dd.get("newLimit") is not None else c["new"]["perDay"]),
                    "new_limit_today": None, "preset": c.get("name", ""), "review_limit_today": None}
        if retention is None and not optimize:
            return current()
        if self.pending:
            raise ValueError("Bitte die Lernsitzung zuerst pausieren.")
        if optimize:
            import anki_bruecke
            params, items = anki_bruecke.optimize(self, d["id"])
            if not params or not items:
                raise ValueError("Noch nicht genügend verwertbare Wiederholungen für eine persönliche FSRS-Optimierung. Die bisherigen Parameter bleiben erhalten.")
            if len(params) != 21 or not all(math.isfinite(x) for x in params):
                raise ValueError("Es konnten keine gültigen Parameter ermittelt werden. Die bisherigen Parameter bleiben erhalten.")
            own_name = "Day by Day · " + str(d["id"])
            if conf_raw.get("name") != own_name:
                new = json.loads(json.dumps(conf_raw)); new["id"] = max(now_ms(), max(self.store.confs) + 1); new["name"] = own_name
                conf_raw = new
                dd = self.store.decks[d["id"]]; dd["conf"] = new["id"]; self.store.save_deck(dd)
            conf_raw["fsrsParams6"] = list(params)
            self.store.save_conf(conf_raw)
            return {**current(), "message": f"FSRS-Optimierung abgeschlossen ({items} verwertbare Trainingsbeispiele)."}
        retention = float(retention); new_limit = int(new_limit)
        if not .70 <= retention <= .99 or not 0 <= new_limit <= 9999:
            raise ValueError("Ungültige Einstellungen.")
        dd = self.store.decks[d["id"]]; dd["desiredRetention"] = retention; dd["newLimit"] = new_limit
        self.store.save_deck(dd)
        return {**current(), "message": "Einstellungen für diesen Stapel gespeichert."}

    # ------------------------------------------------ Import und Export (über anki_bruecke)
    def import_package(self, raw):
        if self.pending:
            raise ValueError("Bitte laufende Lernsitzung zuerst pausieren.")
        if not raw.startswith(b"PK"):
            raise ValueError("Bitte ein Anki-.apkg-Paket wählen.")
        self.backup()
        import anki_bruecke
        summary = anki_bruecke.import_package(self, raw)
        message = f"Anki-Import: {summary['new']} neue, {summary['updated']} aktualisierte, {summary['duplicate']} unveränderte Notizen."
        if summary["conflicting"] or summary["missing"]:
            message += f" {summary['conflicting']} Konflikte, {summary['missing']} nicht zuordenbare/ungültige Notizen. Bitte prüfen."
        return {**self.deck_list(), "message": message, "import_summary": summary}

    def export_package(self, did=None, with_scheduling=True):
        if self.deck is not None:
            raise ValueError("Bitte die Sitzung zuerst pausieren.")
        import anki_bruecke
        return anki_bruecke.export_package(self, None if did is None else self.exists(did)["id"], bool(with_scheduling))

    def import_text(self, data):
        from lerneditor import import_text
        return import_text(self, data)
