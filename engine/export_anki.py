"""Übernahme einer Anki-Sammlung in das eigene Format von Day by Day.

Liest die Sammlung über die Anki-Bibliothek, aber nur aus einer Kopie: die
Originaldatei wird nie geöffnet, nur kopiert. Schreibt eine neue Datei
`lernstand.sqlite3` und kopiert die Medien in einen eigenen Ordner.

Aufruf: python export_anki.py <Anki-Datenordner> <Zielordner>
"""
import json, shutil, sqlite3, sys, tempfile, time
from pathlib import Path

SCHEMA = """
create table meta(key text primary key, value text not null);
create table deck_configs(id integer primary key, name text not null, config text not null);
create table decks(id integer primary key, name text not null unique, config_id integer, kind text not null, extra text not null);
create table notetypes(id integer primary key, name text not null, kind text not null, css text not null, fields text not null, templates text not null, extra text not null);
create table notes(id integer primary key, guid text not null, notetype_id integer not null, mod integer not null, tags text not null, fields text not null);
create table cards(id integer primary key, note_id integer not null, deck_id integer not null, ord integer not null,
  type integer not null, queue integer not null, due integer not null, ivl integer not null, factor integer not null,
  reps integer not null, lapses integer not null, left integer not null, odue integer not null, odid integer not null,
  flags integer not null, mod integer not null, data text not null);
create table revlog(id integer primary key, card_id integer not null, ease integer not null, ivl integer not null,
  last_ivl integer not null, factor integer not null, time integer not null, type integer not null);
create index cards_note on cards(note_id); create index cards_deck on cards(deck_id); create index revlog_card on revlog(card_id);
"""

def export(src: Path, dest: Path) -> dict:
    from anki.collection import Collection
    dest.mkdir(parents=True, exist_ok=True)
    out_db = dest / "lernstand.sqlite3"
    if out_db.exists():
        raise SystemExit("Ziel existiert schon – es wird nichts überschrieben.")
    with tempfile.TemporaryDirectory() as td:
        # Nur auf einer Kopie arbeiten (inklusive WAL, damit nichts fehlt).
        for name in ("collection.anki2", "collection.anki2-wal"):
            if (src / name).exists():
                shutil.copy2(src / name, Path(td) / name)
        col = Collection(str(Path(td) / "collection.anki2"))
        try:
            db = sqlite3.connect(out_db)
            db.executescript(SCHEMA)
            meta = {
                "format": "daybyday-lernstand-1",
                "source": "anki",
                "exported_at": str(int(time.time())),
                "crt": str(col.crt),
                "rollover": str(col.get_config("rollover", 4)),
                "today": str(col.sched.today),
                "next_day_at": str(col.sched.day_cutoff),
                "next_pos": str(col.get_config("nextPos", 1)),
                "fsrs": json.dumps(bool(col.get_config("fsrs", False))),
            }
            db.executemany("insert into meta values(?,?)", meta.items())
            db.executemany("insert into deck_configs values(?,?,?)",
                           [(c["id"], c["name"], json.dumps(c, ensure_ascii=False)) for c in col.decks.all_config()])
            rows = []
            for d in col.decks.all():
                kind = "filtered" if d.get("dyn") else "normal"
                rows.append((d["id"], d["name"], d.get("conf"), kind, json.dumps(d, ensure_ascii=False)))
            db.executemany("insert into decks values(?,?,?,?,?)", rows)
            rows = []
            for m in col.models.all():
                kind = "cloze" if m["type"] == 1 else ("io" if m.get("originalStockKind") == 6 else "standard")
                rows.append((m["id"], m["name"], kind, m.get("css", ""),
                             json.dumps([f["name"] for f in m["flds"]], ensure_ascii=False),
                             json.dumps([{"name": t["name"], "ord": t["ord"], "qfmt": t["qfmt"], "afmt": t["afmt"]} for t in m["tmpls"]], ensure_ascii=False),
                             json.dumps(m, ensure_ascii=False)))
            db.executemany("insert into notetypes values(?,?,?,?,?,?,?)", rows)
            db.executemany("insert into notes values(?,?,?,?,?,?)",
                           ((i, g, m, mod, tags.strip(), json.dumps(flds.split("\x1f"), ensure_ascii=False))
                            for i, g, m, mod, tags, flds in col.db.execute("select id,guid,mid,mod,tags,flds from notes")))
            db.executemany("insert into cards values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           col.db.execute("select id,nid,did,ord,type,queue,due,ivl,factor,reps,lapses,left,odue,odid,flags,mod,coalesce(nullif(data,''),'{}') from cards"))
            db.executemany("insert into revlog values(?,?,?,?,?,?,?,?)",
                           col.db.execute("select id,cid,ease,ivl,lastIvl,factor,time,type from revlog"))
            db.commit()
        finally:
            col.close(discard=True) if "discard" in Collection.close.__code__.co_varnames else col.close()
    media_src, media_dest = src / "collection.media", dest / "medien"
    media_dest.mkdir(exist_ok=True)
    copied = 0
    if media_src.is_dir():
        for f in media_src.iterdir():
            if f.is_file():
                shutil.copy2(f, media_dest / f.name)
                copied += 1
    report = counts(out_db)
    report["media"] = copied
    return report

def counts(path: Path) -> dict:
    db = sqlite3.connect(path)
    r = {t: db.execute(f"select count(*) from {t}").fetchone()[0] for t in ("decks", "deck_configs", "notetypes", "notes", "cards", "revlog")}
    db.close()
    return r

if __name__ == "__main__":
    print(json.dumps(export(Path(sys.argv[1]), Path(sys.argv[2])), indent=1))
