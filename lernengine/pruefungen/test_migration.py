"""Prüft die Übernahme: vollständig, inhaltsgleich, Original unverändert."""
import hashlib, json, shutil, sqlite3, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "migration"))
from export_anki import export

def digest(folder: Path) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}

def check(src: Path) -> dict:
    before = digest(src)
    out = Path(tempfile.mkdtemp()) / "neu"
    report = export(src, out)
    assert digest(src) == before, "Original wurde verändert"
    # Vergleich mit den Rohdaten der Sammlung (eigene Kopie, ohne Anki-Bibliothek)
    td = Path(tempfile.mkdtemp()); shutil.copy2(src / "collection.anki2", td / "c.anki2")
    if (src / "collection.anki2-wal").exists(): shutil.copy2(src / "collection.anki2-wal", td / "c.anki2-wal")
    a = sqlite3.connect(td / "c.anki2"); a.create_collation("unicase", lambda x, y: (x.lower() > y.lower()) - (x.lower() < y.lower()))
    b = sqlite3.connect(out / "lernstand.sqlite3")
    res = {}
    def same(name, qa, qb, conv=lambda r: r):
        ra = [conv(r) for r in a.execute(qa)]; rb = list(b.execute(qb))
        res[name] = {"anki": len(ra), "neu": len(rb), "gleich": ra == [tuple(x) for x in rb]}
    same("Karten", "select id,nid,did,ord,type,queue,due,ivl,factor,reps,lapses,left,odue,odid,flags,mod,coalesce(nullif(data,''),'{}') from cards order by id",
         "select * from cards order by id")
    same("Notizen", "select id,guid,mid,mod,trim(tags),flds from notes order by id", "select id,guid,notetype_id,mod,tags,fields from notes order by id",
         conv=lambda r: (*r[:5], json.dumps(r[5].split("\x1f"), ensure_ascii=False)))
    same("Verlauf", "select id,cid,ease,ivl,lastIvl,factor,time,type from revlog order by id", "select * from revlog order by id")
    res["Stapel"] = {"anki": a.execute("select count() from decks").fetchone()[0], "neu": report["decks"]}
    res["Stapel"]["gleich"] = res["Stapel"]["anki"] == res["Stapel"]["neu"]
    media_a = sorted(p.name for p in (src / "collection.media").iterdir()) if (src / "collection.media").exists() else []
    media_b = sorted(p.name for p in (out / "medien").iterdir())
    res["Medien"] = {"anki": len(media_a), "neu": len(media_b), "gleich": media_a == media_b and all(
        (src / "collection.media" / n).read_bytes() == (out / "medien" / n).read_bytes() for n in media_a)}
    res["Original unverändert"] = True
    try:
        export(src, out); res["Kein Überschreiben"] = False
    except SystemExit:
        res["Kein Überschreiben"] = True
    return res

if __name__ == "__main__":
    allok = True
    for s in sys.argv[1:]:
        r = check(Path(s)); print(s, json.dumps(r, ensure_ascii=False))
        allok &= all(v if isinstance(v, bool) else v["gleich"] for v in r.values())
    print("ALLES GLEICH" if allok else "ABWEICHUNG"); sys.exit(0 if allok else 1)
