"""Persistent backup preferences, complete manual archives and opt-in configurable rolling backups."""
from pathlib import Path
import json,os,re,secrets,time,tempfile
from backup_bundle import full_backup

class BackupManager:
    def __init__(self,engine,planner,docs,exams):
        self.engine,self.stores=engine,(planner,docs,exams)
        self.file=engine.path.parent/"Day-by-Day-Sicherungseinstellungen.json"
        default=engine.path.parent/"Day-by-Day-Sicherungen"
        self.cfg={"folder":str(default),"automatic":True,"hours":6,"days":14,"last_auto":0,"last_manual":0,"id":secrets.token_hex(8)}
        try:
            old=json.loads(self.file.read_text())
            if re.fullmatch(r"[a-f0-9]{16}",str(old.get("id",""))):
                self.cfg.update({k:old[k] for k in self.cfg if k in old})
        except (OSError,ValueError,TypeError):pass
        self.error=""
        self.next_try=0
        self.save()
    def save(self):
        fd,name=tempfile.mkstemp(prefix=".backup-config-",dir=self.file.parent)
        try:
            with os.fdopen(fd,"w") as f:json.dump(self.cfg,f)
            os.replace(name,self.file)
        finally:
            Path(name).unlink(missing_ok=True)
    def status(self):
        return {k:v for k,v in self.cfg.items() if k!="id"}|{"error":self.error}
    def configure(self,data):
        old=self.cfg.copy()
        path=Path(data.get("folder",old["folder"])).expanduser()
        # A selected removable/folder target must actually be present; never silently
        # recreate an unavailable external volume or write into a live database.
        if not path.is_absolute():raise ValueError("Bitte einen absoluten Sicherungsordner auswählen.")
        if path!=Path(old["folder"]) and not path.is_dir():raise ValueError("Der ausgewählte Ordner ist nicht verfügbar.")
        path=path.resolve()
        if path==self.engine.path.resolve() or self.engine.path.resolve() in path.parents:raise ValueError("Bitte einen Ordner außerhalb der aktiven Datenablage wählen.")
        hours=int(data.get("hours",old["hours"]));days=int(data.get("days",old["days"]))
        if not 1<=hours<=168 or not 1<=days<=365:raise ValueError("Bitte gültige Sicherungsintervalle angeben.")
        changed=old["folder"]!=str(path)
        self.cfg.update(folder=str(path),hours=hours,days=days,automatic=data.get("automatic",old["automatic"]) is True)
        if changed:self.cfg["last_auto"]=0
        try:self.save()
        except Exception:self.cfg=old;raise
        self.error="";self.next_try=0
        return self.status()
    def folder(self):
        folder=Path(self.cfg["folder"])
        default=self.engine.path.parent/"Day-by-Day-Sicherungen"
        if folder==default and not folder.exists():folder.mkdir(mode=0o700)
        if not folder.is_dir():raise ValueError("Sicherungsordner nicht erreichbar. Bitte Datenträger verbinden oder Ordner neu wählen.")
        return folder
    def create(self,automatic=False):
        folder=self.folder()
        prefix="Day-by-Day-Sicherung-"
        if automatic:
            folder=folder/"Automatische Zwischenstände"
            folder.mkdir(mode=0o700,exist_ok=True)
            if folder.is_symlink():raise ValueError("Automatischer Sicherungsordner darf kein symbolischer Link sein.")
            prefix="Day-by-Day-Auto-"+self.cfg["id"]+"-"
        result=full_backup(self.engine,*self.stores,folder=folder,prefix=prefix)
        self.cfg["last_auto" if automatic else "last_manual"]=int(time.time())
        self.error=""
        self.save()
        if automatic:self.prune(folder,prefix)
        return result|{"settings":self.status()}
    def prune(self,folder,prefix):
        # Only our own specific, complete auto-archive names; never manual archives.
        pattern=re.compile(re.escape(prefix)+r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{6}\.zip")
        cutoff=time.time()-self.cfg["days"]*86400
        for path in folder.iterdir():
            if pattern.fullmatch(path.name) and not path.is_symlink() and path.is_file() and path.stat().st_mtime<cutoff:
                path.unlink()
    def tick(self,now=None):
        now=time.time() if now is None else now
        if not self.cfg["automatic"] or self.engine.deck is not None or self.engine.pending is not None:return
        if now<self.next_try or now-self.cfg["last_auto"]<self.cfg["hours"]*3600:return
        if self.stores[0].get()["planner"] is None:return
        try:self.create(automatic=True)
        except Exception as exc:
            self.error=str(exc);self.next_try=now+300
