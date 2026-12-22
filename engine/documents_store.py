"""Local module document library. SQLite transactions keep metadata and files together."""
from __future__ import annotations
import sqlite3, json, re, secrets, time, io, zipfile
from pathlib import Path
CATEGORIES=("Vorlesungsfolien","Skripte","Notizen","Literatur","Sonstiges")
FILE_TYPES={
    ".pdf":"application/pdf",".ppt":"application/vnd.ms-powerpoint",".pptx":"application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".doc":"application/msword",".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt":"text/plain",".md":"text/plain",".rtf":"application/rtf",".odt":"application/vnd.oasis.opendocument.text",".odp":"application/vnd.oasis.opendocument.presentation",
    ".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg",".webp":"image/webp",".gif":"image/gif",
    ".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",".xls":"application/vnd.ms-excel",".csv":"text/csv",
    ".key":"application/octet-stream",".pages":"application/octet-stream"
}
MAX_DOCUMENT=50*1024*1024
def ident(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",value):raise ValueError("Ungültige Kennung.")
    return value
def clean_text(v,limit,empty=False):
    if not isinstance(v,str) or len(v)>limit or (not empty and not v.strip()):raise ValueError("Ungültige oder zu lange Eingabe.")
    return v.strip() if not empty else v
def safe_filename(name):
    name=clean_text(name,255)
    if any(c in name for c in "/\\\0\r\n") or name in (".",".."):raise ValueError("Ungültiger Dateiname.")
    ext=Path(name).suffix.lower()
    if ext not in FILE_TYPES:raise ValueError("Dieses Dateiformat wird noch nicht unterstützt.")
    return name,FILE_TYPES[ext]

class DocumentsStore:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS module_workspace(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, tree TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, module_id TEXT NOT NULL, course_id TEXT NOT NULL, title TEXT NOT NULL, category TEXT NOT NULL, filename TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, created INTEGER NOT NULL, content BLOB NOT NULL);
        CREATE INDEX IF NOT EXISTS documents_module ON documents(module_id,course_id);
        """)
    def close(self):self.db.close()
    def tree(self):
        r=self.db.execute("SELECT revision,tree FROM module_workspace WHERE id=1").fetchone()
        return (r["revision"],json.loads(r["tree"])) if r else (0,None)
    def list(self):
        return [dict(r) for r in self.db.execute("SELECT id,module_id,course_id,title,category,filename,mime,size,created FROM documents ORDER BY created DESC,id")]
    def get(self):
        rev,tree=self.tree();return {"revision":rev,"tree":tree,"documents":self.list()}
    def save(self,tree,revision):
        if not isinstance(tree,dict) or not isinstance(tree.get("folders"),list) or not isinstance(tree.get("modules"),list):raise ValueError("Ungültige Modulstruktur.")
        if len(tree["folders"])>1000 or len(tree["modules"])>1000:raise ValueError("Zu viele Module oder Ordner.")
        folders={};modules={}
        for f in tree["folders"]:
            i=ident(f["id"]);clean_text(f["name"],255);parent=f["parent"]
            if parent:ident(parent)
            if i in folders:raise ValueError("Doppelte Ordnerkennung.")
            folders[i]=parent
        for i,parent in folders.items():
            seen={i}
            while parent:
                if parent not in folders or parent in seen:raise ValueError("Ungültige Ordnerhierarchie.")
                seen.add(parent);parent=folders[parent]
        for m in tree["modules"]:
            i=ident(m["id"]);clean_text(m["name"],255);clean_text(m.get("notes",""),100000,True)
            if m.get("folder") and m["folder"] not in folders:raise ValueError("Modulordner nicht gefunden.")
            if i in modules:raise ValueError("Doppelte Modulkennung.")
            if not isinstance(m.get("courses"),list) or len(m["courses"])>1000:raise ValueError("Ungültige Veranstaltungen.")
            courses=set()
            for c in m["courses"]:
                ci=ident(c["id"]);clean_text(c["name"],255);clean_text(c.get("kind",""),100);clean_text(c.get("notes",""),100000,True)
                if ci in courses:raise ValueError("Doppelte Veranstaltungen.")
                courses.add(ci)
            modules[i]=courses
        raw=json.dumps(tree,ensure_ascii=False)
        if len(raw.encode())>4*1024*1024:raise ValueError("Modulstruktur zu groß.")
        with self.db:
            current,_=self.tree()
            if revision!=current:raise ValueError("Die Modulstruktur wurde in einem anderen Fenster geändert. Bitte neu laden.")
            for d in self.list():
                if d["module_id"] not in modules or (d["course_id"] and d["course_id"] not in modules[d["module_id"]]):raise ValueError("Dieser Bereich enthält Dokumente. Bitte verschiebe oder lösche sie zuerst.")
            self.db.execute("INSERT INTO module_workspace(id,revision,tree) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,tree=excluded.tree",(current+1,raw))
        return self.get()
    def target(self,module_id,course_id):
        ident(module_id)
        if course_id:ident(course_id)
        _,tree=self.tree()
        m=next((x for x in (tree or {}).get("modules",[]) if x["id"]==module_id),None)
        if m is None or (course_id and not any(x["id"]==course_id for x in m["courses"])):raise ValueError("Modul oder Veranstaltung nicht gefunden.")
    def upload(self,meta,content):
        mid,cid=meta["module_id"],meta.get("course_id","");self.target(mid,cid)
        filename,mime=safe_filename(meta["filename"])
        title=clean_text(meta.get("title") or Path(filename).stem,255)
        cat=meta.get("category") or "Sonstiges"
        if cat not in CATEGORIES:raise ValueError("Ungültige Dokumentenkategorie.")
        if not 0<len(content)<=MAX_DOCUMENT:raise ValueError("Datei ist leer oder größer als 50 MB.")
        i=secrets.token_hex(16)
        with self.db:self.db.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?)",(i,mid,cid,title,cat,filename,mime,len(content),int(time.time()*1000),content))
        return {"documents":self.list(),"id":i}
    def replace_content(self,i,content):
        """Neue Fassung einer Datei (z. B. aus Stud.IP aktualisiert); Titel, Ort und Kategorie bleiben."""
        if not 0<len(content)<=MAX_DOCUMENT:raise ValueError("Datei ist leer oder größer als 50 MB.")
        with self.db:
            if self.db.execute("UPDATE documents SET content=?,size=? WHERE id=?",(content,len(content),ident(i))).rowcount!=1:raise ValueError("Dokument nicht gefunden.")
    def update(self,meta):
        i=ident(meta["id"]);mid,cid=meta["module_id"],meta.get("course_id","");self.target(mid,cid)
        title=clean_text(meta["title"],255);cat=meta["category"]
        if cat not in CATEGORIES:raise ValueError("Ungültige Dokumentenkategorie.")
        with self.db:
            if self.db.execute("UPDATE documents SET module_id=?,course_id=?,title=?,category=? WHERE id=?",(mid,cid,title,cat,i)).rowcount!=1:raise ValueError("Dokument nicht gefunden.")
        return {"documents":self.list()}
    def remove(self,i):
        with self.db:
            if self.db.execute("DELETE FROM documents WHERE id=?",(ident(i),)).rowcount!=1:raise ValueError("Dokument nicht gefunden.")
        return {"documents":self.list()}
    def read(self,i):
        row=self.db.execute("SELECT filename,mime,content FROM documents WHERE id=?",(ident(i),)).fetchone()
        if not row:raise ValueError("Dokument nicht gefunden.")
        return row["filename"],row["mime"],row["content"]
    def backup(self,out=None):
        data=self.get()
        # Backup format is ordinary readable originals plus module metadata; no filesystem paths from uploads.
        memory=out is None
        if memory:out=io.BytesIO()
        with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
            z.writestr("module-und-dokumente.json",json.dumps(data,ensure_ascii=False,indent=2))
            for d in data["documents"]:
                fn,_,raw=self.read(d["id"]);z.writestr("Dokumente/"+d["id"]+"/"+fn,raw)
        return out.getvalue() if memory else None
