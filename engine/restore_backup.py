"""Inspect a full backup without touching live data; restore only after validation."""
from pathlib import Path
import argparse,fcntl,json,os,sqlite3,stat,tempfile,uuid,zipfile,datetime,shutil,sys

REQUIRED=("collection.anki2","planer.sqlite3","module-dokumente.sqlite3","pruefungstraining.sqlite3")
OWN="lernstand/lernstand.sqlite3"
TABLES={"collection.anki2":{"col","cards","notes","revlog"},OWN:{"meta","decks","notetypes","notes","cards","revlog"},"planer.sqlite3":{"planner"},
        "module-dokumente.sqlite3":{"module_workspace","documents"},"pruefungstraining.sqlite3":{"exams"}}

def manifest(z):
    seen=set()
    for member in z.infolist():
        name=member.filename.rstrip("/")
        parts=name.split("/")
        if not name or any(not p or p in (".","..") or "\\" in p or "\x00" in p for p in parts):
            raise ValueError("Unsicherer Dateipfad in der Sicherung.")
        # macOS installations may use case-insensitive file systems.
        key=name.casefold()
        if key in seen:raise ValueError("Doppelte Datei in der Sicherung.")
        seen.add(key)
        kind=stat.S_IFMT(member.external_attr>>16)
        if kind not in (0,stat.S_IFREG,stat.S_IFDIR) or member.flag_bits&1:
            raise ValueError("Unzulässige oder verschlüsselte Datei in der Sicherung.")
    if z.getinfo("Sicherung.json").file_size>65536:raise ValueError("Ungültige Sicherungsinformationen.")
    m=json.loads(z.read("Sicherung.json"))
    if not isinstance(m,dict) or m.get("format")!=1 or m.get("app")!="Day by Day":
        raise ValueError("Dies ist keine kompatible vollständige Day-by-Day-Sicherung.")
    names={i.filename for i in z.infolist()}
    for name in required_for("AnkiEngine/"+OWN in names):
        try: info=z.getinfo("AnkiEngine/"+name)
        except KeyError:raise ValueError("Die Sicherung ist unvollständig: "+name)
        if info.is_dir() or info.file_size<100:raise ValueError("Die Sicherung ist unvollständig: "+name)
    return m

def required_for(own):
    """Mit eigener Lern-Engine ersetzt lernstand.sqlite3 die Anki-Sammlung als Pflichtdatei."""
    return (OWN,)+REQUIRED[1:] if own else REQUIRED

def inspect_archive(archive_path):
    with zipfile.ZipFile(archive_path) as z:
        m=manifest(z)
        damaged=z.testzip()
        if damaged:raise ValueError("Die Sicherungsdatei ist beschädigt.")
        return {"created":str(m.get("created",""))[:100],"version":str(m.get("version",""))[:30],
                "bytes":Path(archive_path).stat().st_size,"files":len(z.infolist())}

def validate_databases(stage):
    for name in required_for((stage/OWN).is_file()):
        db=stage/name
        if not db.is_file():raise ValueError("Sicherungsdatei fehlt: "+name)
        with sqlite3.connect(f"{db.as_uri()}?mode=ro",uri=True) as conn:
            conn.create_collation("unicase",lambda a,b:(a.casefold()>b.casefold())-(a.casefold()<b.casefold()))
            if conn.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise ValueError("Beschädigte Datenbank: "+name)
            tables={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not TABLES[name]<=tables:raise ValueError("Unvollständige Datenbank: "+name)

def restore(archive_path,root):
    root=Path(root).absolute();root.parent.mkdir(parents=True,exist_ok=True)
    guard=None
    if root.exists():
        if root.is_symlink() or not root.is_dir():raise ValueError("Datenordner ungültig.")
        guard=open(root/".day-by-day-engine.lock","a+")
        try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:guard.close();raise ValueError("Day by Day läuft noch. Bitte die andere App-Instanz beenden und erneut versuchen.")
    try:
        with tempfile.TemporaryDirectory(prefix=".daybyday-restore-",dir=root.parent) as tmp:
            stage=Path(tmp)/"AnkiEngine";stage.mkdir()
            with zipfile.ZipFile(archive_path) as z:
                manifest(z)
                for member in z.infolist():
                    parts=member.filename.rstrip("/").split("/")
                    if parts[0]!="AnkiEngine":continue
                    if len(parts)==1:
                        if member.is_dir():continue
                        raise ValueError("Ungültiger Datenordner in der Sicherung.")
                    if parts[1]==".day-by-day-engine.lock":raise ValueError("Ungültige Sperrdatei in der Sicherung.")
                    out=stage.joinpath(*parts[1:])
                    if member.is_dir():out.mkdir(parents=True,exist_ok=True);continue
                    out.parent.mkdir(parents=True,exist_ok=True)
                    with z.open(member) as source,open(out,"xb") as target:shutil.copyfileobj(source,target)
            validate_databases(stage)
            old=root.parent/("AnkiEngine-vor-Wiederherstellung-"+datetime.datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6])
            moved=False
            if root.exists():root.rename(old);moved=True
            try:stage.rename(root)
            except Exception:
                if moved:old.rename(root)
                raise
            return str(old) if moved else ""
    finally:
        if guard:guard.close()

def previous_path(path,root):
    path=Path(path).absolute();root=Path(root).absolute()
    if path.parent!=root.parent or not path.name.startswith("AnkiEngine-vor-Wiederherstellung-") or path.is_symlink() or not path.is_dir():
        raise ValueError("Der vorherige Datenstand wurde nicht gefunden.")
    if any((path/name).is_symlink() for name in REQUIRED+(OWN,)):raise ValueError("Ungültige Datenbank im vorherigen Stand.")
    return path

def switch_previous(path,root):
    root=Path(root).absolute();path=previous_path(path,root)
    guard=None
    previous_guard=open(path/".day-by-day-engine.lock","a+")
    try:
        try:fcntl.flock(previous_guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError("Der frühere Datenstand ist gerade geöffnet.")
        if root.exists():
            if root.is_symlink() or not root.is_dir():raise ValueError("Datenordner ungültig.")
            guard=open(root/".day-by-day-engine.lock","a+")
            try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError("Day by Day läuft noch.")
        validate_databases(path)
        old=root.parent/("AnkiEngine-vor-Wiederherstellung-"+datetime.datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6])
        moved=False
        if root.exists():root.rename(old);moved=True
        try:path.rename(root)
        except Exception:
            if moved:old.rename(root)
            raise
        return str(old) if moved else ""
    finally:
        if guard:guard.close()
        previous_guard.close()

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("archive");p.add_argument("--root",default=str(Path.home()/"Library/Application Support/Day by Day Neustart/AnkiEngine"));p.add_argument("--inspect",action="store_true");p.add_argument("--previous",action="store_true");p.add_argument("--json",action="store_true");a=p.parse_args()
    try:
        if a.previous:
            if a.inspect:
                path=previous_path(a.archive,a.root)
                validate_databases(path)
                result={"created":"","version":"","bytes":0}
            else:result={"previous":switch_previous(a.archive,a.root)}
        elif a.inspect:result=inspect_archive(a.archive)
        else:result={"previous":restore(a.archive,a.root)}
        print(json.dumps({"ok":True,**result},ensure_ascii=False) if a.json or a.inspect else "Bisherige Daten gesichert unter: "+(result["previous"] or "(noch keine vorhanden)"))
    except Exception as exc:
        msg=str(exc) if isinstance(exc,ValueError) else ("Die ZIP ist beschädigt oder keine vollständige Day-by-Day-Sicherung." if isinstance(exc,(zipfile.BadZipFile,KeyError)) else str(exc))
        if a.json or a.inspect:print(json.dumps({"ok":False,"error":msg},ensure_ascii=False))
        else:print(msg,file=sys.stderr)
        sys.exit(1)
