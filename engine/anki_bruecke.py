"""Brücke zu Anki-Dateien. Die Anki-Bibliothek dient hier nur noch als Umwandler
(Übernahme, .apkg-Import/-Export) und als Rechenwerk für die FSRS-Optimierung.
Gelernt wird ausschließlich mit der eigenen Engine."""
import hashlib, json, shutil, sqlite3, tempfile, time
from pathlib import Path

import lernrender as R


def migrate(anki_dir: Path, data_dir: Path) -> dict:
    """Einmalige Übernahme: liest nur eine Kopie der Anki-Sammlung."""
    from export_anki import export
    return export(anki_dir, data_dir / "lernstand")


def _csum(text):
    return int(hashlib.sha1(R.strip_html(text).encode("utf-8")).hexdigest()[:8], 16)


def to_anki(engine, folder: Path, deck_ids=None):
    """Baut eine Anki-Sammlung aus dem eigenen Lernstand (für Export und Optimierung)."""
    from anki.collection import Collection
    st = engine.store
    col = Collection(str(folder / "collection.anki2"))
    db = st.db
    decks = [d for d in st.decks.values() if deck_ids is None or d["id"] in deck_ids]
    did_list = [d["id"] for d in decks]
    ph = ",".join("?" * len(did_list)) or "NULL"
    card_rows = db.execute(f"select id,note_id,deck_id,ord,type,queue,due,ivl,factor,reps,lapses,left,odue,odid,flags,mod,data from cards where deck_id in ({ph})", did_list).fetchall()
    nids = sorted({r[1] for r in card_rows})
    note_rows = [db.execute("select id,guid,notetype_id,mod,tags,fields from notes where id=?", (n,)).fetchone() for n in nids]
    # Optionsgruppen
    conf_map = {}
    for cid in {d.get("conf") or 1 for d in decks}:
        c = json.loads(json.dumps(st.confs.get(cid) or st.confs.get(1)))
        if cid == 1:
            base = col.decks.get_config(1); base.update({k: v for k, v in c.items() if k not in ("id", "mod", "usn")}); col.decks.update_config(base); conf_map[cid] = 1
        else:
            nid_ = col.decks.add_config_returning_id(c.get("name", "Optionen"))
            base = col.decks.get_config(nid_); base.update({k: v for k, v in c.items() if k not in ("id", "mod", "usn", "name")}); col.decks.update_config(base); conf_map[cid] = nid_
    deck_map = {}
    for d in sorted(decks, key=lambda d: d["name"].count("::")):
        if d["id"] == 1:
            deck_map[1] = 1
        else:
            deck_map[d["id"]] = col.decks.id(d["name"])
        dd = col.decks.get(deck_map[d["id"]]); dd["conf"] = conf_map.get(d.get("conf") or 1, 1); col.decks.save(dd)
    # Notiztypen
    model_map = {}
    for mid in {r[2] for r in note_rows}:
        m = json.loads(json.dumps(st.models[mid]))
        name = m["name"]
        while col.models.by_name(m["name"]):
            m["name"] = name + " (Day by Day)"
            name = m["name"]
        m["id"] = 0
        col.models.add_dict(m)
        model_map[mid] = col.models.by_name(m["name"])["id"]
    for i, g, mid, mod, tags, flds in note_rows:
        vals = json.loads(flds); m = st.models[mid]
        sortf = m.get("sortf", 0)
        col.db.execute("insert into notes(id,guid,mid,mod,usn,tags,flds,sfld,csum,flags,data) values(?,?,?,?,?,?,?,?,?,?,?)",
                       i, g, model_map[mid], mod, -1, (" " + tags + " ") if tags else "", "\x1f".join(vals), R.strip_html(vals[sortf] if sortf < len(vals) else ""), _csum(vals[0] if vals else ""), 0, "")
    for r in card_rows:
        col.db.execute("insert into cards(id,nid,did,ord,mod,usn,type,queue,due,ivl,factor,reps,lapses,left,odue,odid,flags,data) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       r[0], r[1], deck_map[r[2]], r[3], r[15], -1, r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11], r[12], deck_map.get(r[13], 0) if r[13] else 0, r[14], r[16])
    cids = [r[0] for r in card_rows]
    for chunk in range(0, len(cids), 500):
        part = cids[chunk:chunk + 500]
        for row in db.execute("select id,card_id,ease,ivl,last_ivl,factor,time,type from revlog where card_id in (%s)" % ",".join("?" * len(part)), part):
            col.db.execute("insert into revlog(id,cid,usn,ease,ivl,lastIvl,factor,time,type) values(?,?,?,?,?,?,?,?,?)", row[0], row[1], -1, *row[2:])
    mdir = Path(col.media.dir())
    for f in st.media_dir.iterdir():
        if f.is_file():
            shutil.copy2(f, mdir / f.name)
    return col, deck_map


def export_package(engine, did, with_scheduling):
    from anki.collection import DeckIdLimit
    from anki import import_export_pb2
    with tempfile.TemporaryDirectory() as td:
        ids = None if did is None else engine.subtree(did)
        col, deck_map = to_anki(engine, Path(td), ids)
        try:
            out = Path(td) / "Day-by-Day.apkg"
            limit = DeckIdLimit(deck_map[did]) if did is not None else None
            col.export_anki_package(out_path=str(out), options=import_export_pb2.ExportAnkiPackageOptions(with_scheduling=with_scheduling, with_deck_configs=True, with_media=True), limit=limit)
            raw = out.read_bytes()
        finally:
            col.close()
    if len(raw) > 512 * 1024 * 1024:
        raise ValueError("Sicherung zu groß für den Browser. Die Daten bleiben lokal gespeichert.")
    return raw


def optimize(engine, did):
    """FSRS-Parameter aus dem eigenen Verlauf (Ankis Rechenwerk, gleiche Ergebnisse wie bisher)."""
    with tempfile.TemporaryDirectory() as td:
        col, deck_map = to_anki(engine, Path(td), engine.subtree(did))
        try:
            d = engine.store.decks[did]
            conf = engine.store.confs.get(d.get("conf") or 1) or {}
            name = d["name"].replace("\\", "\\\\").replace('"', '\\"')
            resp = col._backend.compute_fsrs_params(search='deck:"' + name + '"', current_params=conf.get("fsrsParams6", []), ignore_revlogs_before_ms=0,
                                                   num_of_relearning_steps=len(conf.get("lapse", {}).get("delays", [])), health_check=False)
            return list(resp.params), int(resp.fsrs_items)
        finally:
            col.close()


def import_package(engine, raw):
    from anki.collection import Collection
    from anki import import_export_pb2
    st = engine.store; db = st.db
    summary = {"new": 0, "updated": 0, "duplicate": 0, "conflicting": 0, "missing": 0}
    with tempfile.TemporaryDirectory() as td:
        pkg = Path(td) / "paket.apkg"; pkg.write_bytes(raw)
        col = Collection(str(Path(td) / "collection.anki2"))
        try:
            opts = import_export_pb2.ImportAnkiPackageOptions(with_scheduling=True, with_deck_configs=True, merge_notetypes=True)
            res = col.import_anki_package(import_export_pb2.ImportAnkiPackageRequest(package_path=str(pkg), options=opts))
            summary["missing"] = len(res.log.missing_notetype) + len(res.log.missing_deck) + len(res.log.empty_first_field)
            db.execute("begin")
            # Optionsgruppen
            conf_map = {}
            for c in col.decks.all_config():
                same = next((x for x in st.confs.values() if x.get("name") == c["name"]), None)
                if c["id"] == 1 or same:
                    conf_map[c["id"]] = same["id"] if same else 1
                else:
                    c = dict(c); c["id"] = max(int(time.time() * 1000), max(st.confs) + 1); st.save_conf(c); conf_map[c["id"]] = c["id"]
            # Stapel
            deck_map = {}
            for d in sorted(col.decks.all(), key=lambda d: d["name"].count("::")):
                if d.get("dyn"):
                    continue
                if d["id"] == 1 and not col.db.scalar("select count() from cards where did=1"):
                    continue
                mine = engine.deck_id_for_name(d["name"], create=True)
                deck_map[d["id"]] = mine
                dd = st.decks[mine]
                if dd.get("conf") in (None, 1) and d.get("conf"):
                    dd["conf"] = conf_map.get(d["conf"], 1); st.save_deck(dd)
            # Notiztypen
            model_map = {}
            for m in col.models.all():
                mine = st.models.get(m["id"])
                if mine and [f["name"] for f in mine["flds"]] == [f["name"] for f in m["flds"]] and len(mine["tmpls"]) == len(m["tmpls"]):
                    model_map[m["id"]] = m["id"]
                    continue
                m = json.loads(json.dumps(m))
                if mine:
                    m["id"] = st.new_id("notetypes")
                st.save_model(m); model_map[col.models.get(m["id"])["id"] if col.models.get(m["id"]) else m["id"]] = m["id"]
                model_map[m["id"]] = m["id"]
            guids = {g: (i, mod) for i, g, mod in db.execute("select id, guid, mod from notes")}
            note_map = {}
            for i, g, mid, mod, tags, flds in col.db.execute("select id,guid,mid,mod,tags,flds from notes"):
                fields = flds.split("\x1f"); tid = model_map.get(mid, mid)
                if g in guids:
                    mine_id, mine_mod = guids[g]
                    cur = db.execute("select fields from notes where id=?", (mine_id,)).fetchone()[0]
                    if json.loads(cur) != fields and mod > mine_mod:
                        db.execute("update notes set fields=?, tags=?, mod=? where id=?", (json.dumps(fields, ensure_ascii=False), tags.strip(), mod, mine_id)); summary["updated"] += 1
                    else:
                        summary["duplicate"] += 1
                    continue
                new_id = i if not db.execute("select 1 from notes where id=?", (i,)).fetchone() else st.new_id("notes")
                db.execute("insert into notes values(?,?,?,?,?,?)", (new_id, g, tid, mod, tags.strip(), json.dumps(fields, ensure_ascii=False)))
                note_map[i] = new_id; summary["new"] += 1
            card_map = {}
            for r in col.db.execute("select id,nid,did,ord,type,queue,due,ivl,factor,reps,lapses,left,odue,odid,flags,mod,coalesce(nullif(data,''),'{}') from cards"):
                if r[1] not in note_map:
                    continue
                cid = r[0] if not db.execute("select 1 from cards where id=?", (r[0],)).fetchone() else st.new_id("cards")
                did = deck_map.get(r[13] or r[2]) or deck_map.get(r[2]) or engine.deck_id_for_name("Importiert", create=True)
                queue = r[5] if r[5] not in (-2, -3) else r[4]
                db.execute("insert into cards values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (cid, note_map[r[1]], did, r[3], r[4], queue, r[12] if r[13] else r[6], r[7], r[8], r[9], r[10], r[11], 0, 0, r[14], r[15], r[16]))
                card_map[r[0]] = cid
            for row in col.db.execute("select id,cid,ease,ivl,lastIvl,factor,time,type from revlog"):
                if row[1] in card_map:
                    rid = row[0]
                    while db.execute("select 1 from revlog where id=?", (rid,)).fetchone():
                        rid += 1
                    db.execute("insert into revlog values(?,?,?,?,?,?,?,?)", (rid, card_map[row[1]], *row[2:]))
            pos = db.execute("select coalesce(max(due),0)+1 from cards where type=0").fetchone()[0]
            st.set_meta("next_pos", max(pos, int(st.meta.get("next_pos", 1))))
            db.execute("commit")
            mdir = Path(col.media.dir())
            for f in mdir.iterdir():
                if f.is_file() and not (st.media_dir / f.name).exists():
                    shutil.copy2(f, st.media_dir / f.name)
        except Exception:
            try:
                db.execute("rollback")
            except Exception:
                pass
            st.reload()
            raise
        finally:
            col.close()
    st.reload()
    return summary
