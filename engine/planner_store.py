"""Small versioned local JSON snapshot for planner records; separate from Anki and documents."""
import sqlite3,json
from datetime import date
FIELDS=("tasks","deadlines","sessions","plans","slots","questions","notes","absences")
MAX=12*1024*1024
class PlannerStore:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS planner (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, body TEXT NOT NULL)")
        self.db.commit()
    def get(self):
        row=self.db.execute("SELECT revision,body FROM planner WHERE id=1").fetchone()
        return {"revision":row[0],"planner":json.loads(row[1])} if row else {"revision":0,"planner":None}
    def save(self,data,revision):
        if not isinstance(data,dict) or data.get("schema")!=1 or type(revision) is not int:
            raise ValueError("Ungültige Planerdaten.")
        for k in FIELDS:
            v=data.get(k)
            if not isinstance(v,list) or len(v)>10000 or not all(isinstance(x,dict) for x in v):
                raise ValueError("Ungültige Planerliste: "+k)
        if not isinstance(data.get("thesis"),dict) or not isinstance(data.get("focus"),str) or len(data["focus"])>10000:
            raise ValueError("Ungültige Planungsdaten.")
        if "onboardingComplete" in data and type(data["onboardingComplete"]) is not bool:
            raise ValueError("Ungültiger Tutorialstatus.")
        if not isinstance(data.get("profileName",""),str) or len(data.get("profileName",""))>80:
            raise ValueError("Ungültiger Vorname.")
        if data.get("palette") not in ("rose","mist","editorial") or data.get("font") not in ("baskerville","georgia","system"):
            raise ValueError("Ungültige Darstellung.")
        works=data.get("works",[])
        if not isinstance(works,list) or len(works)>1000 or not all(isinstance(w,dict) and isinstance(w.get("id"),str) and w["id"] and isinstance(w.get("title"),str) and isinstance(w.get("kind"),str) and isinstance(w.get("docs"),list) and isinstance(w.get("literature"),list) for w in works):
            raise ValueError("Ungültige wissenschaftliche Arbeiten.")
        if len({w["id"] for w in works})!=len(works):raise ValueError("Doppelte Arbeits-ID.")
        if data.get("theme","light") not in ("light","dark","system") or not isinstance(data.get("hiddenViews",[]),list) or not all(isinstance(x,str) for x in data.get("hiddenViews",[])):
            raise ValueError("Ungültige Einstellungen.")
        try:
            if date.fromisoformat(data["weekStart"]).weekday()!=0:raise ValueError()
        except (ValueError,TypeError,KeyError):raise ValueError("Ungültiger Wochenbeginn.") from None
        assignments=data.get("deckAssignments",{})
        if not isinstance(assignments,dict) or len(assignments)>10000 or not all(isinstance(k,str) and k.isdigit() and isinstance(v,dict) and isinstance(v.get("moduleId"),str) and isinstance(v.get("courseId"),str) for k,v in assignments.items()):
            raise ValueError("Ungültige Stapelzuordnungen.")
        timer=data.get("focusTimer",{})
        if not isinstance(timer,dict):raise ValueError("Ungültiger Fokus-Timer.")
        hidden=data.get("hiddenCalendar",[])
        if not isinstance(hidden,list) or len(hidden)>10000 or not all(isinstance(x,dict) and isinstance(x.get("key"),str) and len(x["key"])<=4000 and isinstance(x.get("label"),str) for x in hidden):raise ValueError("Ungültige ausgeblendete Kalendereinträge.")
        raw=json.dumps(data,ensure_ascii=False,allow_nan=False)
        if len(raw.encode())>MAX:raise ValueError("Planerdaten zu groß.")
        with self.db:
            current=self.get()["revision"]
            if current!=revision:raise ValueError("Planerdaten wurden in einem anderen Fenster geändert. Bitte neu laden.")
            self.db.execute("INSERT INTO planner(id,revision,body) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,body=excluded.body",(current+1,raw))
        return {"revision":current+1}
    def close(self):self.db.close()
