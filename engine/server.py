#!/usr/bin/env python3
"""Day by Day local Anki bridge (AGPL-3.0-or-later). Uses official anki==26.11.
No network service other than the local loopback HTTP server. No existing Anki
profile is opened. Anki's own Rust scheduler and SQLite collection are authoritative.
"""
from __future__ import annotations
import argparse, base64, subprocess, sys, csv, hashlib, fcntl, html, io, json, mimetypes, os, re, secrets, tempfile, time, webbrowser, shutil
from pathlib import Path
# Das mitgelieferte Python kennt die Zertifikate von macOS nicht zuverlässig.
# Für HTTPS-Verbindungen (z. B. zur KI-Prüfung) das certifi-Paket verwenden.
try:
    import certifi
    if not os.environ.get("SSL_CERT_FILE") and os.path.isfile(certifi.where()):
        os.environ["SSL_CERT_FILE"]=certifi.where()
except Exception:
    pass
from http.server import BaseHTTPRequestHandler, HTTPServer
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urlsplit, parse_qs
from importlib.metadata import version
from anki.collection import Collection
from anki import import_export_pb2, notetypes_pb2, card_rendering_pb2
from anki.scheduler.v3 import CardAnswer
from planner_store import PlannerStore
from backup_bundle import full_backup
from editor_bridge import NoteEditor
from documents_store import DocumentsStore, MAX_DOCUMENT
from exams import ExamStore
from voice import MAX_AUDIO
from zotero_bridge import bibliography as zotero_bibliography, collections as zotero_collections

ROOT=Path(__file__).resolve().parent

# ---- Hintergrundbild der Startseite (V38): eigene Datei im Datenordner, nicht in den Planerdaten
# ---- Dokumentvorschau (V38): Vorschaubilder über die Quick-Look-Funktion von macOS
QUICKLOOK="/usr/bin/qlmanage"
def doc_tempname(name):
    name=re.sub(r'[\\/:\x00-\x1f]+',"_",str(name or "Dokument")).strip(". ") or "Dokument"
    return name[-120:]
def document_thumb(docs,cache,i,size=480,tool=QUICKLOOK):
    size=1400 if int(size or 0)>600 else 480
    key=f"{re.sub(r'[^A-Za-z0-9_-]','',str(i))}-{size}.png"
    hit=cache/key
    if hit.is_file():return {"image":"data:image/png;base64,"+base64.b64encode(hit.read_bytes()).decode()}
    name,_mime,raw=docs.read(i)
    if not Path(tool).exists():return {"image":""}
    with tempfile.TemporaryDirectory(prefix="dbd-vorschau-") as tmp:
        src=Path(tmp)/doc_tempname(name);src.write_bytes(raw)
        try:subprocess.run([tool,"-t","-s",str(size),"-o",tmp,str(src)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=25,check=False)
        except (OSError,subprocess.TimeoutExpired):return {"image":""}
        out=Path(tmp)/(src.name+".png")
        if not out.is_file() or out.stat().st_size<100:return {"image":""}
        png=out.read_bytes()
    cache.mkdir(parents=True,exist_ok=True);tmpf=cache/(".tmp-"+key);tmpf.write_bytes(png);os.replace(tmpf,hit)
    return {"image":"data:image/png;base64,"+base64.b64encode(png).decode()}
def document_temp_copy(docs,i):
    """Legt eine Arbeitskopie im temporären Ordner „Day by Day Dokumente“ ab (für Vorschau und Mac-Programme)."""
    name,_mime,raw=docs.read(i)
    folder=Path(tempfile.gettempdir())/"Day by Day Dokumente";folder.mkdir(parents=True,exist_ok=True)
    target=folder/doc_tempname(name);target.write_bytes(raw)
    return target
def document_preview_file(docs,i):
    return {"path":str(document_temp_copy(docs,i).resolve())}
def document_open_external(docs,i,opener="/usr/bin/open"):
    """Öffnet ein Dokument im passenden Mac-Programm (z. B. Vorschau) – die App selbst bleibt, wo sie ist."""
    if sys.platform!="darwin" or not Path(opener).exists():
        docs.read(i);raise ValueError("Externes Öffnen gibt es nur in der Mac-App. Lade die Datei stattdessen herunter.")
    target=document_temp_copy(docs,i)
    subprocess.Popen([opener,str(target)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return {"ok":True}
# ---- Fokusmusik (V38.1): Spotify-Playlist in der Spotify-App für den Mac starten und anhalten
OSASCRIPT="/usr/bin/osascript"
def spotify_uri(value):
    v=str(value or "").strip()
    m=re.fullmatch(r"spotify:(playlist|album|track|artist|show|episode):([A-Za-z0-9]{10,40})",v)
    if m:return f"spotify:{m.group(1)}:{m.group(2)}"
    m=re.fullmatch(r"https://open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(?:embed/)?(playlist|album|track|artist|show|episode)/([A-Za-z0-9]{10,40})(?:[?#].*)?",v)
    if m:return f"spotify:{m.group(1)}:{m.group(2)}"
    raise ValueError("Bitte einen Spotify-Link einfügen (z. B. https://open.spotify.com/playlist/…).")
# Spotify startet unsichtbar im Hintergrund (open -g -j) und kommt nicht nach vorne.
# resume=True setzt eine angehaltene Wiedergabe an derselben Stelle fort, statt die Playlist neu zu beginnen.
SPOTIFY_PLAY_SCRIPT=["on run argv","set theUri to item 1 of argv","set wantResume to ((item 2 of argv) is \"1\")",
    "if application \"Spotify\" is not running then","do shell script \"/usr/bin/open -g -j -a Spotify\"",
    "repeat 40 times","if application \"Spotify\" is running then exit repeat","delay 0.25","end repeat","delay 1.5","set wantResume to false","end if",
    "tell application \"Spotify\"","if wantResume then","if player state is paused then","play","return \"resumed\"","else if player state is playing then","return \"playing\"","end if","end if",
    "play track theUri","end tell","return \"started\"","end run"]
def focus_music(action,uri="",runner=subprocess.run,tool=OSASCRIPT,resume=False):
    if sys.platform!="darwin" or not Path(tool).exists():raise ValueError("Spotify lässt sich nur in der Mac-App steuern.")
    if action=="play":
        target=spotify_uri(uri)
        args=[tool]+[x for line in SPOTIFY_PLAY_SCRIPT for x in ("-e",line)]+[target,"1" if resume else "0"]
    elif action=="pause":
        script=["if application \"Spotify\" is running then","tell application \"Spotify\" to pause","end if"]
        args=[tool]+[x for line in script for x in ("-e",line)]
    else:raise ValueError("Unbekannte Aktion.")
    r=runner(args,capture_output=True,text=True,timeout=30)
    if r.returncode!=0:
        err=(r.stderr or "")
        if "-1743" in err or "not allowed" in err.lower() or "nicht berechtigt" in err.lower():
            raise ValueError("Day by Day darf Spotify noch nicht steuern. Erlaube es unter Systemeinstellungen → Datenschutz & Sicherheit → Automation → Day by Day → Spotify.")
        if "-1728" in err or "-10814" in err or "can’t get application" in err.lower() or "can't get application" in err.lower() or "application isn" in err.lower():
            raise ValueError("Die Spotify-App ist auf diesem Mac nicht installiert.")
        raise ValueError("Spotify hat nicht reagiert. Ist die Spotify-App angemeldet?")
    return {"ok":True,"result":(getattr(r,"stdout","") or "").strip()}
HOME_BG="startseite-hintergrund.jpg"
HOME_BG_MAX=8*1024*1024
def home_bg_save(root,raw):
    if not raw or len(raw)>HOME_BG_MAX:raise ValueError("Das Bild ist zu groß. Bitte ein kleineres Bild wählen.")
    if not raw.startswith(b"\xff\xd8\xff"):raise ValueError("Bitte ein Bild (JPEG, PNG oder HEIC) auswählen.")
    target=Path(root)/HOME_BG;tmp=target.with_name(".tmp-"+HOME_BG)
    with open(tmp,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    os.replace(tmp,target)
    return {"ok":True,"version":int(time.time()*1000)}
HOME_BG_LIBRARY={"morgennebel":"Morgennebel","duenen":"Dünen","meer":"Meer","wald":"Wald","abendrot":"Abendrot","nacht":"Nacht","polarlicht":"Polarlicht","rose":"Rosé","salbei":"Salbei","papier":"Papier","schiefer":"Schiefer"}
def home_bg_library():
    folder=ROOT/"hintergruende"
    return {"items":[{"id":k,"label":v} for k,v in HOME_BG_LIBRARY.items() if (folder/(k+".jpg")).is_file()]}
def home_bg_preset(root,name):
    if name not in HOME_BG_LIBRARY:raise ValueError("Dieses Bild gibt es in der Bibliothek nicht.")
    src=ROOT/"hintergruende"/(name+".jpg")
    if not src.is_file():raise ValueError("Die Bildbibliothek fehlt in dieser Installation.")
    return home_bg_save(root,src.read_bytes())
def home_bg_get(root):
    target=Path(root)/HOME_BG
    if not target.is_file() or target.is_symlink():return {"image":""}
    return {"image":"data:image/jpeg;base64,"+base64.b64encode(target.read_bytes()).decode()}
def home_bg_remove(root):
    target=Path(root)/HOME_BG
    if target.is_file() and not target.is_symlink():target.unlink()
    return {"ok":True}

# ---- Update-Prüfung (V38): fragt höchstens alle 6 Stunden die neueste GitHub-Veröffentlichung ab.
UPDATE_REPO="Lina-bit-alt/day-by-day"
_update_cache={"at":0,"data":None}
def app_version():
    import plistlib
    for plist in (ROOT.parent.parent/"Info.plist",ROOT.parent/"Info.plist"):
        try:
            with open(plist,"rb") as f:v=str(plistlib.load(f).get("CFBundleShortVersionString","")).strip()
            if re.fullmatch(r"\d+(\.\d+){0,3}",v):return v
        except Exception:pass
    return ""
def _vtuple(v):
    m=re.fullmatch(r"v?(\d+(?:\.\d+){0,3})",str(v or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()
def update_check(force=False,fetch=None):
    now=time.time();current=app_version()
    if not force and _update_cache["data"] and now-_update_cache["at"]<6*3600:
        return {**_update_cache["data"],"current":current,"newer":_vtuple(_update_cache["data"].get("latest"))>_vtuple(current)}
    def default_fetch():
        import urllib.request
        req=urllib.request.Request(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest",headers={"Accept":"application/vnd.github+json","User-Agent":"DayByDay-Updatecheck"})
        with urllib.request.urlopen(req,timeout=8) as r:return json.loads(r.read(1024*1024))
    try:rel=(fetch or default_fetch)()
    except Exception:raise ValueError("Die Update-Prüfung hat GitHub gerade nicht erreicht. Bitte später erneut versuchen.") from None
    tag=str(rel.get("tag_name",""));latest=tag[1:] if tag.startswith("v") else tag
    if not _vtuple(latest):raise ValueError("Die neueste Veröffentlichung hat keine lesbare Versionsnummer.")
    page=str(rel.get("html_url",""))
    if not page.startswith(f"https://github.com/{UPDATE_REPO}/releases/"):page=f"https://github.com/{UPDATE_REPO}/releases/latest"
    dmg=""
    for a in rel.get("assets") or []:
        url=str(a.get("browser_download_url",""));name=str(a.get("name",""))
        if name.lower().endswith(".dmg") and url.startswith(f"https://github.com/{UPDATE_REPO}/releases/download/"):dmg=url;break
    data={"latest":latest,"name":str(rel.get("name") or ("Day by Day "+latest))[:120],"notes":str(rel.get("body") or "")[:6000],"published":str(rel.get("published_at") or "")[:40],"page":page,"dmg":dmg,"checked":int(now*1000)}
    _update_cache.update(at=now,data=data)
    return {**data,"current":current,"newer":_vtuple(latest)>_vtuple(current)}
MAX_IMPORT=512*1024*1024
GRADES=(CardAnswer.AGAIN,CardAnswer.HARD,CardAnswer.GOOD,CardAnswer.EASY)
MEDIA={"png","jpg","jpeg","gif","webp","bmp","avif","svg","mp3","wav","ogg","oga","opus","m4a","aac","mp4","m4v","webm","mov","flac"}
class SafeCard(HTMLParser):
    tags=set("div span p br hr b strong i em u s strike sub sup small big blockquote ul ol li dl dt dd table tbody thead tfoot caption colgroup col tr th td code pre h1 h2 h3 h4 h5 h6 font center mark abbr ins del img audio video source style".split())
    blocked=set("script iframe object embed form textarea button select noscript svg math".split())
    void=set("br hr img source col".split())
    def __init__(self,media):
        super().__init__(convert_charrefs=True); self.out=[];self.skip=0;self.media=media;self.style=False
    def handle_starttag(self,tag,attrs):
        if tag in self.blocked:self.skip+=1;return
        if self.skip or tag not in self.tags:return
        safe=[]
        for k,v in attrs:
            v=v or ""
            if k=="src" and tag in {"img","audio","video","source"}:
                url=self.media(v)
                if url:safe.append(("src",url))
            elif k in {"class","id","alt","title","width","height","colspan","rowspan","dir","lang","type"}:safe.append((k,v))
            elif k in {"align","valign"} and v.lower() in {"left","right","center","justify","top","middle","bottom","baseline"}:safe.append((k,v))
            elif (tag,k) in {("ol","start"),("li","value"),("col","span"),("colgroup","span")} and re.fullmatch(r"-?\d{1,9}",v):safe.append((k,v))
            elif tag=="ol" and k=="reversed":safe.append((k,"reversed"))
            elif tag=="font" and k in {"color","face","size"}:safe.append((k,v))
            elif k=="style" and not re.search(r"url\s*\(|@import|expression\s*\(|behavior\s*:",v,re.I):safe.append((k,v))
        if tag in {"audio","video"}:safe += [("controls","controls"),("preload","none")]
        if tag=="style":self.style=True
        self.out.append("<"+tag+"".join(" "+k+'="'+html.escape(v,quote=True)+'"' for k,v in safe)+">")
    def handle_endtag(self,tag):
        if tag in self.blocked:
            self.skip=max(0,self.skip-1);return
        if self.skip:return
        if tag=="style":self.style=False
        if tag in self.tags and tag not in self.void:self.out.append("</"+tag+">")
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in self.void:self.handle_endtag(tag)
    def handle_data(self,data):
        if self.skip:return
        if self.style:
            # Style is a raw-text HTML element: escaping > or quotes would break valid CSS.
            # Escape literal < so CSS cannot open an HTML end tag.
            if not re.search(r"url\s*\(|@import|expression\s*\(|behavior\s*:",data,re.I):self.out.append(data.replace("<",r"\3c "))
        else:self.out.append(html.escape(data))

class Engine:
    def __init__(self,path:Path):
        path.mkdir(parents=True,exist_ok=True)
        self.path=path
        self.lock=(path/".day-by-day-engine.lock").open("a+")
        try:fcntl.flock(self.lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise RuntimeError("Day by Day Anki-Engine läuft bereits. Bitte das bestehende Terminal verwenden.")
        self.col=Collection(str(path/"collection.anki2"))
        self.deck=None;self.pending=None;self.session_id=None;self.answers=0
        self.media_token=secrets.token_urlsafe(24)
        self.ensure_fsrs()
    def ensure_fsrs(self):
        did=self.col.decks.current()["id"]
        cfg=self.col.decks.get_deck_configs_for_update(did)
        if not cfg.fsrs:
            self.col._backend.update_deck_configs(target_deck_id=did,configs=[y.config for y in cfg.all_config],removed_config_ids=[],mode=0,card_state_customizer=cfg.card_state_customizer,limits=cfg.current_deck.limits,new_cards_ignore_review_limit=cfg.new_cards_ignore_review_limit,fsrs=True,apply_all_parent_limits=cfg.apply_all_parent_limits,fsrs_reschedule=False,fsrs_health_check=cfg.fsrs_health_check)
    def exists(self,did):
        d=self.col.decks.get(int(did),default=False)
        if not d:raise ValueError("Stapel nicht gefunden.")
        return d
    def valid_media_name(self,name):
        return bool(name and Path(name).name==name and name not in {".",".."} and "/" not in name and "\\" not in name and "\x00" not in name and Path(name).suffix.lower().lstrip(".") in MEDIA and not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:",name))
    def media_url(self,name):
        name=str(name)
        root=Path(self.col.media.dir())
        for candidate in dict.fromkeys((name,unquote(name))):
            if self.valid_media_name(candidate) and (root/candidate).is_file():
                return f"/media/{self.media_token}/{quote(candidate,safe='')}"
        return ""
    def field_html(self,raw):
        def sound(m):
            name=m[1];url=self.media_url(name)
            if not url:return ''
            tag='video' if Path(name).suffix.lower() in {'.mp4','.webm','.mov','.m4v'} else 'audio'
            return f'<{tag} src="{html.escape(name,quote=True)}"></{tag}>'
        raw=re.sub(r"\[sound:([^\]]+)\]",sound,str(raw),flags=re.I)
        parser=SafeCard(self.media_url);parser.feed(raw);parser.close();return "".join(parser.out)
    def typed_expected(self,card):
        marker=re.search(r"\[\[type:([^\]]+)\]\]",card.render_output().question_text)
        if not marker:return None
        name=marker[1];fields=dict(card.note().items())
        if name.startswith('cloze:'):
            raw=self.col.extract_cloze_for_typing(fields.get(name[6:],''),card.ord+1)
        else:
            if name not in fields:return None
            raw=fields[name]
        return self.col._backend.strip_html(text=raw,mode=card_rendering_pb2.StripHtmlRequest.NORMAL).strip()
    def compare_typed(self,token,provided):
        if not self.pending or not secrets.compare_digest(str(token),self.pending[0]):raise ValueError("Diese Karte ist nicht mehr aktuell.")
        expected=self.typed_expected(self.pending[1])
        if expected is None:raise ValueError("Diese Karte hat keine Eingabeantwort.")
        provided=str(provided)
        if len(provided)>100000:raise ValueError("Antwort zu lang.")
        diff=self.col.compare_answer(expected,provided,combining=True,ignore_case=False)
        return {"expected":expected,"provided":provided,"diff":self.field_html(diff)}
    def clean_html(self,raw,card,answer=False):
        # The Anki renderer provides the template and AV tags. Imported scripts
        # are intentionally not executed; native IO/MC are rendered in our UI.
        av={"q":card.question_av_tags(),"a":card.answer_av_tags() if answer else []}
        def replace(m):
            tags=av[m[1]];index=int(m[2])
            if index>=len(tags):return ""
            name=getattr(tags[index],"filename","")
            url=self.media_url(name)
            if not url:return ""
            tag="video" if Path(name).suffix.lower() in {".mp4",".webm",".mov",".m4v"} else "audio"
            # Feed basename back through the sanitizer for URL rewriting.
            return f'<{tag} src="{html.escape(name,quote=True)}"></{tag}>'
        raw=re.sub(r"\[anki:play:([qa]):(\d+)\]",replace,str(raw))
        raw=re.sub(r"\[\[type:[\s\S]*?\]\]","",raw)
        parser=SafeCard(self.media_url);parser.feed(raw);parser.close();return "".join(parser.out)
    def deck_list(self):
        tree=self.col.sched.deck_due_tree();counts={}
        def visit(n):
            due=int(n.review_uncapped)+sum(visit(child) for child in n.children)
            counts[str(n.deck_id)]={"new":n.new_count,"learning":n.learn_count,"review":n.review_count,"total":n.total_including_children,"uncapped":n.review_uncapped,"review_due":max(int(n.review_count),due)}
            return due
        visit(tree)
        out=[]
        for d in self.col.decks.all_names_and_ids(skip_empty_default=True):
            out.append({"id":str(d.id),"name":d.name,**counts.get(str(d.id),{"new":0,"learning":0,"review":0,"total":0,"uncapped":0})})
        return {"decks":out,"version":version("anki"),"fsrs":bool(self.col.decks.get_deck_configs_for_update(self.col.decks.current()["id"]).fsrs),"database":str(self.path),"active_deck":str(self.deck["id"]) if self.deck else None}
    def start(self,did,extra=()):
        d=self.exists(did);self.col.decks.select(int(did));self.ensure_fsrs();self.deck=d;self.pending=None;self.session_id=secrets.token_urlsafe(20);self.answers=0
        self.extend_scope_reviews(int(did));self.answered=[]
        return self.next()
    def extend_scope_reviews(self,did):
        # A parent deck limit alone does not lift its children's daily limits.
        # Anki still owns all ordering and scheduling; extend only today's
        # review allowances, leaving new-card limits and presets intact.
        node=self.col.sched.deck_due_tree(int(did))
        def visit(n):
            due=int(n.review_uncapped)+sum(visit(child) for child in n.children)
            if int(n.deck_id)>0 and due>int(n.review_count):
                self.col._backend.extend_limits(deck_id=int(n.deck_id),new_delta=0,review_delta=due-int(n.review_count))
            return due
        return visit(node) if node else 0
    def scope_due_reviews(self):
        if self.deck is None:return 0
        node=self.col.sched.deck_due_tree(int(self.deck["id"]))
        def sum_due(n):return int(n.review_uncapped)+sum(sum_due(c) for c in n.children)
        return max(int(node.review_count),sum_due(node)) if node else 0
    def state_counts(self,q):
        return {"new":int(q.new_count),"learning":int(q.learning_count),"review":max(int(q.review_count),self.scope_due_reviews())}
    def next(self,prefer=None):
        if self.deck is None:raise ValueError("Bitte zuerst einen Stapel öffnen.")
        if self.pending is not None:return self.pending[3]
        q=self.col.sched.get_queued_cards(fetch_limit=200 if prefer else 1)
        if not q.cards:
            info=self.col.sched.congratulations_info()
            # Exhausting the daily review limit is not completion. Continue
            # with Anki's own (per-day) limit extension, preserving preset.
            if info.review_remaining or self.scope_due_reviews():
                self.extend_scope_reviews(int(self.deck["id"]))
                q=self.col.sched.get_queued_cards(fetch_limit=1)
                info=self.col.sched.congratulations_info()
            if not q.cards:
                review=max(self.scope_due_reviews(),int(q.review_count),int(info.review_remaining));learning=max(int(q.learning_count),int(info.learn_remaining));new=int(q.new_count)
                status="review_open" if review else "waiting" if learning else "new_open" if new else "complete"
                return {"status":status,"deck":self.deck["name"],"deck_id":str(self.deck["id"]),"counts":{"new":new,"learning":learning,"review":review},"wait_seconds":int(info.secs_until_next_learn),"new_limit_reached":bool(info.new_remaining),"buried":bool(info.have_sched_buried or info.have_user_buried),"answers":self.answers}
        queued=next((c for c in q.cards if prefer and int(c.card.id)==int(prefer)),q.cards[0]);card=self.col.get_card(queued.card.id);card.start_timer()
        note=card.note();template=note.note_type().get("tmpls",[]);tm=template[card.ord] if card.ord<len(template) else {}
        token=secrets.token_urlsafe(24)
        fields=dict(note.items())
        references=set()
        for value in fields.values():
            for m in re.finditer(r"""(?:src\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))|\[sound:([^\]]+)\])""",value,re.I):
                references.add(html.unescape(next(x for x in m.groups() if x is not None)))
        data={"status":"card","token":token,"session":self.session_id,"deck":self.deck["name"],"deck_id":str(self.deck["id"]),"counts":self.state_counts(q),"answers":self.answers,"kind":["new","learning","review"][int(queued.queue)],"card":{"id":str(card.id),"note_id":str(note.id),"ordinal":int(card.ord),"type":note.note_type()["name"],"fields":fields,"qfmt":tm.get("qfmt",""),"question":self.clean_html(card.question(),card),"answer":self.clean_html(card.answer(),card,True),"intervals":list(self.col.sched.describe_next_states(queued.states)),"typed":self.typed_expected(card) is not None,"scripted":bool(re.search(r"<script\b|\son[a-z]+\s*=",card.render_output().question_text+" "+card.render_output().answer_text,flags=re.I)),"field_html":{name:self.field_html(value) for name,value in fields.items()},"media":{name:self.media_url(name) for name in references if self.media_url(name)} }}
        self.pending=(token,card,queued.states,data)
        return data
    def answer(self,token,rating):
        if not self.pending or not secrets.compare_digest(str(token),self.pending[0]):raise ValueError("Diese Karte wurde bereits bewertet oder die Sitzung wurde gewechselt.")
        if type(rating) is not int or rating not in range(1,5):raise ValueError("Ungültige Bewertung.")
        _,card,states,_=self.pending
        answer=self.col.sched.build_answer(card=card,states=states,rating=GRADES[rating-1])
        self.col.sched.answer_card(answer)
        self.pending=None;self.answers+=1
        if not hasattr(self,'answered'):self.answered=[]
        self.answered.append(int(card.id))
        try:return self.next()
        except Exception as exc:
            return {"status":"card_error","deck":self.deck["name"],"deck_id":str(self.deck["id"]),"answers":self.answers,"counts":{"new":0,"learning":0,"review":self.scope_due_reviews()},"message":"Bewertung gespeichert. Nächste Karte konnte nicht geladen werden: "+str(exc)}
    def review_hold(self,token,action):
        # Notfall-Anki-Modus: Zurückstellen/Aussetzen ohne Rückgängig.
        if not self.pending or not secrets.compare_digest(str(token),self.pending[0]):raise ValueError("Diese Karte ist nicht mehr aktuell.")
        card=self.pending[1]
        if action=="bury":self.col.sched.bury_cards([card.id],manual=True)
        elif action=="suspend":self.col.sched.suspend_cards([card.id])
        elif action=="suspend_note":self.col.sched.suspend_cards(list(self.col.card_ids_of_note(card.nid)))
        else:raise ValueError("Unbekannte Aktion.")
        self.pending=None;data=self.next();data["message"]={"bury":"Karte für heute übersprungen.","suspend":"Karte ausgesetzt.","suspend_note":"Notiz ausgesetzt."}[action];return data
    def undo_answer(self):
        # Letzte Bewertung dieser Sitzung mit Ankis eigenem Rückgängig zurücknehmen und die Karte erneut zeigen.
        if self.deck is None:raise ValueError("Bitte zuerst einen Stapel öffnen.")
        stack=getattr(self,'answered',[])
        if not stack:raise ValueError("In dieser Lernrunde gibt es keine bewertete Karte zum Zurückgehen.")
        status=self.col.undo_status()
        if not status.undo:raise ValueError("Die letzte Bewertung kann nicht mehr zurückgenommen werden.")
        if status.undo!=self.col.tr.actions_answer_card():raise ValueError("Seit der letzten Bewertung wurde etwas anderes geändert (z. B. die Karte bearbeitet). Zurückgehen ist deshalb nicht möglich.")
        self.col.undo()
        last=stack.pop();self.pending=None;self.answers=max(0,self.answers-1)
        data=self.next(prefer=last)
        if data.get("status")=="card" and str(data["card"]["id"])==str(last):data["undone"]=True
        return data
    def pause(self):
        self.pending=None;self.deck=None;self.session_id=None;self.answered=[]
        return self.deck_list()
    def backup(self):
        folder=self.path/"backups";folder.mkdir(exist_ok=True)
        self.col.create_backup(backup_folder=str(folder),force=True,wait_for_completion=True)
    def import_package(self,raw):
        if self.pending:raise ValueError("Bitte laufende Lernsitzung zuerst pausieren.")
        if not raw.startswith(b"PK"):raise ValueError("Bitte ein Anki-.apkg-Paket wählen.")
        self.backup()
        with tempfile.NamedTemporaryFile(suffix=".apkg") as f:
            f.write(raw);f.flush()
            options=import_export_pb2.ImportAnkiPackageOptions(with_scheduling=True,with_deck_configs=True,merge_notetypes=True)
            result=self.col.import_anki_package(import_export_pb2.ImportAnkiPackageRequest(package_path=f.name,options=options))
        self.ensure_fsrs()
        log=result.log
        summary={"new":len(log.new),"updated":len(log.updated),"duplicate":len(log.duplicate),"conflicting":len(log.conflicting),"missing":len(log.missing_notetype)+len(log.missing_deck)+len(log.empty_first_field)}
        message=f"Anki-Import: {summary['new']} neue, {summary['updated']} aktualisierte, {summary['duplicate']} unveränderte Notizen."
        if summary['conflicting'] or summary['missing']:message+=f" {summary['conflicting']} Konflikte, {summary['missing']} nicht zuordenbare/ungültige Notizen. Bitte prüfen."
        return {**self.deck_list(),"message":message,"import_summary":summary}
    def export_package(self,did=None,with_scheduling=True):
        if self.deck is not None:raise ValueError("Bitte die Sitzung zuerst pausieren.")
        from anki.collection import DeckIdLimit
        limit=DeckIdLimit(int(self.exists(did)["id"])) if did is not None else None
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/"Day-by-Day.apkg"
            self.col.export_anki_package(out_path=str(out),options=import_export_pb2.ExportAnkiPackageOptions(with_scheduling=bool(with_scheduling),with_deck_configs=True,with_media=True),limit=limit)
            if out.stat().st_size>MAX_IMPORT:raise ValueError("Sicherung zu groß für den Browser. Die Daten bleiben lokal gespeichert.")
            return out.read_bytes()
    def create_deck(self,name):
        name=str(name).strip()
        if not name or len(name)>240 or any(not part.strip() for part in name.split("::")):raise ValueError("Bitte einen gültigen Stapelnamen eingeben.")
        did=self.col.decks.id(name);return {**self.deck_list(),"created":str(did)}
    def rename_deck(self,did,name,parent=None,merge=False):
        if self.deck is not None:raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if not isinstance(name,str):raise ValueError("Bitte einen gültigen Stapelnamen eingeben.")
        leaf=name.strip()
        if not leaf or "::" in leaf or '"' in leaf or re.search(r"[\x00-\x1f\x7f]",leaf):
            raise ValueError("Bitte einen einzelnen Stapelnamen ohne ::, Anführungszeichen oder Steuerzeichen eingeben.")
        deck=self.exists(did);old=deck["name"]
        parent=old.rpartition("::")[0] if parent is None else parent
        if not isinstance(parent,str) or (parent and any(not part.strip() or '"' in part or re.search(r"[\x00-\x1f\x7f]",part) for part in parent.split("::"))):
            raise ValueError("Ungültiger übergeordneter Bereich.")
        if parent.casefold()==old.casefold() or parent.casefold().startswith(old.casefold()+"::"):
            raise ValueError("Ein Stapel kann nicht in sich selbst verschoben werden.")
        if int(deck["id"])==1 and parent:raise ValueError("Der Anki-Standardstapel kann nicht verschoben werden.")
        target=parent+"::"+leaf if parent else leaf
        if len(target)>240:raise ValueError("Der Stapelpfad ist zu lang.")
        if old==target:return self.deck_list()
        all_decks=self.col.decks.all_names_and_ids()
        affected=[d for d in all_decks if d.name==old or d.name.startswith(old+"::")]
        excluded={d.id for d in affected}
        other={d.name.casefold() for d in all_decks if d.id not in excluded}
        if merge is True and target.casefold() in other:
            if any(self.exists(d.id).get("dyn") for d in affected):raise ValueError("Dieser Bereich enthält gefilterte Stapel. Bitte zuerst in Anki verwalten.")
            existing=next(d for d in all_decks if d.id not in excluded and d.name.casefold()==target.casefold())
            if self.exists(existing.id).get("dyn"):raise ValueError("Mit einem gefilterten Stapel kann nicht zusammengeführt werden.")
            self.backup()
            self._merge_subtree(old,existing.name)
            return {**self.deck_list(),"merged":str(existing.id),"message":"Stapel mit „%s“ zusammengeführt. Eine Anki-Datenbanksicherung wurde vorher erstellt."%existing.name.split("::")[-1]}
        for d in affected:
            dest=target+d.name[len(old):]
            if len(dest)>240:raise ValueError("Der Pfad eines Unterstapels wird zu lang.")
            if dest.casefold() in other:raise ValueError("Ein Stapel mit diesem Namen oder Unterstapelpfad existiert bereits.")
        self.col.decks.rename(int(deck["id"]),target)
        return self.deck_list()

    def _merge_subtree(self,src,dest):
        # Verschiebt alle Karten aus src (inkl. Unterstapel) in den gleichnamigen Pfad unter dest
        # und entfernt danach die leeren Quellstapel. Lernverlauf bleibt an den Karten.
        names={d.name.casefold():d.name for d in self.col.decks.all_names_and_ids()}
        tree=sorted([d for d in self.col.decks.all_names_and_ids() if d.name==src or d.name.startswith(src+"::")],key=lambda d:d.name.count("::"))
        for d in tree:
            path=dest+d.name[len(src):]
            path=names.get(path.casefold(),path)
            tid=self.col.decks.id(path,create=True)
            cids=self.col.db.list("select id from cards where did=?",int(d.id))
            if cids:self.col.set_deck(cids,int(tid))
        root=next(d for d in tree if d.name==src)
        left=self.col.db.scalar("select count() from cards where did in (%s)"%",".join(str(int(d.id)) for d in tree))
        if left:raise ValueError("Zusammenführen unvollständig – es wurde nichts gelöscht.")
        self.col.decks.remove([int(root.id)])

    def dissolve_deck(self,did,confirmed=False):
        # Entfernt nur diese Stapelebene: Unterstapel rücken eine Ebene nach oben (IDs bleiben),
        # eigene Karten wandern in den übergeordneten Stapel.
        if self.deck is not None:raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if confirmed is not True:raise ValueError("Das Auflösen muss ausdrücklich bestätigt werden.")
        deck=self.exists(did);did=int(deck["id"]);old=deck["name"]
        if did==1:raise ValueError("Der Anki-Standardstapel kann nicht aufgelöst werden.")
        all_decks=self.col.decks.all_names_and_ids()
        affected=[d for d in all_decks if d.name==old or d.name.startswith(old+"::")]
        if any(self.exists(d.id).get("dyn") for d in affected):raise ValueError("Dieser Bereich enthält gefilterte Stapel. Bitte zuerst in Anki verwalten.")
        if not any(d.name.startswith(old+"::") for d in affected):raise ValueError("Dieser Stapel hat keine Unterstapel. Zum Entfernen bitte „Stapel löschen“ verwenden.")
        parent=old.rpartition("::")[0]
        self.backup()
        tmp=(parent+"::" if parent else "")+"__aufloesen_%d"%did
        self.col.decks.rename(did,tmp)
        children=[d for d in self.col.decks.all_names_and_ids() if d.name.startswith(tmp+"::") and "::" not in d.name[len(tmp)+2:]]
        moved=[]
        for c in children:
            leaf=c.name[len(tmp)+2:]
            dest=(parent+"::"+leaf) if parent else leaf
            existing={d.name.casefold():d for d in self.col.decks.all_names_and_ids() if not (d.name==tmp or d.name.startswith(tmp+"::"))}
            if dest.casefold() in existing:self._merge_subtree(c.name,existing[dest.casefold()].name)
            else:self.col.decks.rename(int(c.id),dest)
            moved.append(leaf)
        own=self.col.db.list("select id from cards where did=?",did)
        if own:
            if parent:target=self.col.decks.id_for_name(parent)
            else:target=self.col.decks.id(old,create=True)
            self.col.set_deck(own,int(target))
        if self.col.db.scalar("select count() from cards where did=?",did):raise ValueError("Auflösen unvollständig – bitte Sicherung prüfen.")
        if any(d.name.startswith(tmp+"::") for d in self.col.decks.all_names_and_ids()):raise ValueError("Auflösen unvollständig – bitte Sicherung prüfen.")
        self.col.decks.remove([did])
        msg="„%s“ aufgelöst. %d Unterstapel eine Ebene nach oben verschoben"%(old.split("::")[-1],len(moved))
        if own:msg+=", %d eigene Karten in „%s“ übernommen"%(len(own),(parent or old).split("::")[-1])
        return {**self.deck_list(),"message":msg+". Eine Anki-Datenbanksicherung wurde vorher erstellt."}
    def delete_deck(self,did,confirmed=False):
        if self.deck is not None:raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if confirmed is not True:raise ValueError("Löschen muss ausdrücklich bestätigt werden.")
        deck=self.exists(did);did=int(deck["id"]);old=deck["name"]
        if did==1:raise ValueError("Der Anki-Standardstapel kann nicht gelöscht werden.")
        if deck.get("dyn"):raise ValueError("Gefilterte Stapel bitte in Anki verwalten, damit keine Originalkarten verloren gehen.")
        affected=[d for d in self.col.decks.all_names_and_ids() if d.name==old or d.name.startswith(old+"::")]
        if any(self.exists(d.id).get("dyn") for d in affected):raise ValueError("Dieser Bereich enthält gefilterte Stapel. Bitte zuerst in Anki verwalten.")
        self.backup()
        self.col.decks.remove([did])
        return {**self.deck_list(),"deleted":[str(d.id) for d in affected],"message":"Stapel gelöscht. Eine Anki-Datenbanksicherung wurde vorher erstellt."}

    def reset_deck(self,did,confirmed=False):
        # Setzt alle Karten des Stapels (inkl. Unterstapel) auf "neu" zurück.
        # Notizen, Karten und der Bewertungsverlauf (Revlog) bleiben erhalten.
        if self.deck is not None:raise ValueError("Bitte zuerst die Lernsitzung pausieren.")
        if confirmed is not True:raise ValueError("Das Zurücksetzen muss ausdrücklich bestätigt werden.")
        deck=self.exists(did);old=deck["name"]
        affected=[d for d in self.col.decks.all_names_and_ids() if d.name==old or d.name.startswith(old+"::")]
        if not affected:raise ValueError("Stapel nicht gefunden.")
        cids=list(self.col.find_cards(" OR ".join("did:%d"%int(d.id) for d in affected)))
        if not cids:return {**self.deck_list(),"reset":0,"message":"Dieser Stapel enthält keine Karten."}
        self.backup()
        self.col.sched.schedule_cards_as_new(cids,restore_position=True,reset_counts=True)
        return {**self.deck_list(),"reset":len(cids),"message":"Lernfortschritt von %d Karten zurückgesetzt. Eine Anki-Datenbanksicherung wurde vorher erstellt."%len(cids)}

    def stock_model(self,kind,name,fields):
        model=self.col.models.by_name(name)
        stock=json.loads(self.col._backend.get_stock_notetype_legacy(kind))
        if model and {f["name"] for f in model["flds"]}==set(fields) and model.get("type")==stock.get("type") and len(model["tmpls"])==len(stock["tmpls"]) and all(a.get("qfmt")==b.get("qfmt") and a.get("afmt")==b.get("afmt") for a,b in zip(model["tmpls"],stock["tmpls"])):
            return model
        candidate="Day by Day · "+name
        existing=self.col.models.by_name(candidate)
        if existing and {f["name"] for f in existing["flds"]}==set(fields) and all(a.get("qfmt")==b.get("qfmt") and a.get("afmt")==b.get("afmt") for a,b in zip(existing["tmpls"],stock["tmpls"])) and len(existing["tmpls"])==len(stock["tmpls"]):return existing
        if existing:candidate+=" "+secrets.token_hex(3)
        stock["name"]=candidate;stock["id"]=0
        self.col.models.add_dict(stock)
        return self.col.models.by_name(candidate)
    def mc_model(self):
        name="Day by Day · Multiple Choice"
        model=self.col.models.by_name(name)
        if model and [f["name"] for f in model["flds"]]==["Question","Options","Correct","Explanation"]:return model
        if model:name+=" "+secrets.token_hex(3)
        model=self.col.models.new(name)
        for k in ("Question","Options","Correct","Explanation"):
            self.col.models.add_field(model,self.col.models.new_field(k))
        template=self.col.models.new_template("Multiple Choice")
        template["qfmt"]="{{Question}}<br>{{Options}}"
        template["afmt"]="{{FrontSide}}<hr>{{Correct}}<br>{{Explanation}}"
        self.col.models.add_template(model,template)
        self.col.models.add_dict(model)
        return self.col.models.by_name(name)
    def add_note(self,data):
        if self.pending:raise ValueError("Bitte die Sitzung zuerst pausieren.")
        did=int(data["deck_id"]);self.exists(did)
        kind=data.get("type","basic")
        # Store attachments in Anki's own media directory, with names managed by Anki.
        def attachments(which):
            out=[]
            for item in data.get(which,[]):
                name=Path(str(item["name"])).name
                raw=base64.b64decode(item["data"],validate=True)
                if len(raw)>20*1024*1024 or not self.valid_media_name(name):raise ValueError("Datei zu groß oder nicht unterstützter Medientyp.")
                fname=self.col.media.write_data(name,raw)
                if Path(fname).suffix.lower() in {".png",".jpg",".jpeg",".gif",".webp",".bmp",".avif",".svg"}:out.append('<img src="'+html.escape(fname,quote=True)+'">')
                else:out.append("[sound:"+fname+"]")
            return "<br>".join(out)
        q=html.escape(str(data.get("question","")).strip()).replace("\n","<br>");a=html.escape(str(data.get("answer","")).strip()).replace("\n","<br>")
        front=attachments("front_media");back=attachments("back_media")
        if kind=="occlusion":
            item=data.get("image") or {}; name=Path(str(item.get("name",""))).name
            raw=base64.b64decode(item.get("data",""),validate=True)
            if not raw or len(raw)>20*1024*1024 or Path(name).suffix.lower() not in {".png",".jpg",".jpeg",".webp",".gif",".bmp",".avif"}:raise ValueError("Bitte ein unterstütztes Bild bis 20 MB auswählen.")
            masks=data.get("masks",[]); occlusions=[]
            if not masks or len(masks)>500:raise ValueError("Mindestens eine und höchstens 500 Flächen erforderlich.")
            import math
            def num(v):
                v=float(v)/100
                if not math.isfinite(v) or not 0<=v<=1.00001:raise ValueError("Ungültige Bildmaske.")
                return v
            for i,mask in enumerate(masks,1):
                x,y,w,h=[num(mask[k]) for k in ("x","y","w","h")]
                if w<=0 or h<=0 or x+w>1.0001 or y+h>1.0001:raise ValueError("Ungültige Bildmaske.")
                shape=mask.get("shape","rect")
                if shape=="ellipse":spec=f"ellipse:left={x:.6f}:top={y:.6f}:rx={w/2:.6f}:ry={h/2:.6f}"
                elif shape=="polygon":
                    points=mask.get("points",[])
                    if len(points)<3 or len(points)>250:raise ValueError("Ungültiges Polygon.")
                    pts=" ".join(f"{x+num(p[0])*w:.6f},{y+num(p[1])*h:.6f}" for p in points)
                    spec=f"polygon:left={x:.6f}:top={y:.6f}:points={pts}"
                else:spec=f"rect:left={x:.6f}:top={y:.6f}:width={w:.6f}:height={h:.6f}"
                occlusions.append("{{c"+str(i)+"::image-occlusion:"+spec+(":oi=1" if data.get("mask_mode")=="all" else "")+"}}")
            fname=self.col.media.write_data(name,raw)
            model=self.stock_model(notetypes_pb2.StockNotetype.KIND_IMAGE_OCCLUSION,"Image Occlusion",["Occlusion","Image","Header","Back Extra","Comments"])
            if not model:raise ValueError("Anki-Bildverdeckungsnotiztyp fehlt.")
            note=self.col.new_note(model);note["Occlusion"]="".join(occlusions);note["Image"]='<img src="'+html.escape(fname,quote=True)+'">';note["Header"]=q;note["Back Extra"]=a
        elif kind=="mc":
            options=[str(x).strip() for x in data.get("choices",[])];correct=sorted(set(int(x) for x in data.get("correct",[])))
            if not q or len(options)<2 or any(not x for x in options) or not correct or any(i<0 or i>=len(options) for i in correct):raise ValueError("Optionen und korrekte Antworten fehlen.")
            note=self.col.new_note(self.mc_model());note["Question"]=q+("<br>"+front if front else "");note["Options"]="<br>".join(html.escape(x) for x in options);note["Correct"]=", ".join(str(i+1) for i in correct);note["Explanation"]=a+("<br>"+back if back else "")
        else:
            models={"basic":"Basic","reverse":"Basic (and reversed card)","typed":"Basic (type in the answer)","cloze":"Cloze"}
            if kind not in models:raise ValueError("Unbekannter Kartentyp.")
            kinds={"basic":notetypes_pb2.StockNotetype.KIND_BASIC,"reverse":notetypes_pb2.StockNotetype.KIND_BASIC_AND_REVERSED,"typed":notetypes_pb2.StockNotetype.KIND_BASIC_TYPING,"cloze":notetypes_pb2.StockNotetype.KIND_CLOZE};model=self.stock_model(kinds[kind],models[kind],["Text","Back Extra"] if kind=="cloze" else ["Front","Back"]);note=self.col.new_note(model)
            if kind=="cloze":
                if not re.search(r"\{\{c[1-9]\d*::",q):raise ValueError("Bitte mindestens eine {{c1::Lücke}} eingeben.")
                note["Text"]=q+("<br>"+front if front else "");note["Back Extra"]=a+("<br>"+back if back else "")
            else:
                if not(q or front) or not(a or back):raise ValueError("Vorderseite und Rückseite fehlen.")
                note["Front"]=q+("<br>"+front if front else "");note["Back"]=a+("<br>"+back if back else "")
        self.col.add_note(note,did)
        return {**self.deck_list(),"message":"Karte(n) in der originalen Anki-Datenbank gespeichert."}
    def history(self,card_id):
        rows=self.col.db.all("select id,ease,ivl,lastIvl,time,type from revlog where cid=? order by id desc limit 2000",int(card_id))
        return {"rows":[{"at":r[0],"rating":r[1],"interval":r[2],"previous":r[3],"milliseconds":r[4],"type":r[5]} for r in rows]}
    def import_text(self,data):
        if self.pending:raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")
        did=int(data["deck_id"]);self.exists(did)
        raw=base64.b64decode(data["data"],validate=True)
        if len(raw)>10*1024*1024:raise ValueError("Textimport: maximal 10 MB.")
        text=raw.decode("utf-8-sig");suffix=Path(str(data["name"])).suffix.lower()
        rows=[];header={}
        if suffix==".json":
            parsed=json.loads(text)
            if not isinstance(parsed,list):raise ValueError("JSON muss eine Liste von Frage-Antwort-Karten sein. Vorschau-Sicherungen sind keine echten Anki-Pakete.")
            for c in parsed:
                if isinstance(c,dict):rows.append([str(c.get("question",c.get("q",c.get("front","")))),str(c.get("answer",c.get("a",c.get("back","")))),str(c.get("tags",""))])
        else:
            if suffix not in {".tsv",".txt",".csv"}:raise ValueError("Bitte TSV, TXT, CSV oder JSON wählen.")
            header={}
            # Understand common Anki text headers. Import only into the explicit target.
            while text.startswith("#") and "\n" in text:
                line,rest=text.split("\n",1)
                if ":" not in line:break
                key,value=line[1:].split(":",1);header[key.strip().lower()]=value.strip().lower();text=rest
            if any(k in header for k in ("deck column","notetype column","guid column","tags column")):raise ValueError("Textdatei enthält spezielle Spaltenzuordnungen. Bitte als einfaches Frage-Antwort-TSV (optional Tags) exportieren oder APKG benutzen.")
            delim={"tab":"\t","comma":",","semicolon":";","pipe":"|","colon":":"}.get(header.get("separator",""))
            if not delim:
                if suffix==".tsv":delim="\t"
                else:
                    try:delim=csv.Sniffer().sniff(text[:4096],delimiters="\t,;|").delimiter
                    except csv.Error:delim="\t" if "\t" in text else ","
            rows=list(csv.reader(io.StringIO(text),delimiter=delim))
            if rows and len(rows[0])>=2 and rows[0][0].strip().lower() in {"frage","question","front","vorderseite"} and rows[0][1].strip().lower() in {"antwort","answer","back","rückseite"}:rows.pop(0)
        if any(len(r)>3 for r in rows):raise ValueError("Mehr als drei Spalten: Bitte Frage, Antwort und optional Tags wählen oder das vollständige APKG importieren.")
        valid=[(r[0],r[1],r[2] if len(r)>2 else "") for r in rows if len(r)>=2 and r[0].strip() and r[1].strip()]
        if not valid:raise ValueError("Keine gültigen Frage-Antwort-Paare gefunden.")
        if len(valid)>100000:raise ValueError("Bitte in kleineren Dateien importieren.")
        self.backup()
        model=self.stock_model(notetypes_pb2.StockNotetype.KIND_BASIC,"Basic",["Front","Back"])
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/"cards.tsv"
            with out.open("w",encoding="utf-8",newline="") as f:
                writer=csv.writer(f,delimiter="\t");writer.writerows(valid)
            meta=self.col.get_csv_metadata(str(out),import_export_pb2.CsvMetadata.TAB)
            meta.deck_id=did;meta.ClearField("deck_column");meta.ClearField("notetype_column");meta.ClearField("guid_column");meta.ClearField("deck_name");meta.tags_column=3;meta.global_notetype.id=model["id"]
            del meta.global_notetype.field_columns[:];meta.global_notetype.field_columns.extend([1,2])
            meta.is_html=header.get("html")=="true";meta.dupe_resolution=import_export_pb2.CsvMetadata.PRESERVE;meta.match_scope=import_export_pb2.CsvMetadata.NOTETYPE_AND_DECK
            result=self.col.import_csv(import_export_pb2.ImportCsvRequest(path=str(out),metadata=meta))
        log=result.log
        return {**self.deck_list(),"message":f"Textimport: {len(log.new)} neue, {len(log.duplicate)+len(log.first_field_match)} bereits vorhandene Notizen. {len(rows)-len(valid)} unvollständige Zeilen übersprungen. Textdateien enthalten keinen früheren Lernstand."}
    def card_preview(self,cid):raise ValueError("Die Kartenvorschau gibt es nur mit der eigenen Lern-Engine. Bitte „Bearbeiten“ verwenden.")
    def card_list(self,did,query="",page=0,status="all"):
        d=self.exists(did)
        def quoted(s):return '"'+str(s).replace(chr(92),chr(92)*2).replace('"',chr(92)+'"')+'"'
        query=str(query).strip();search='deck:'+quoted(d["name"])
        if query:search+=' '+quoted(query)
        ids=list(self.col.find_cards(search))
        page=max(0,min(int(page),max(0,(len(ids)-1)//50)))
        out=[]
        for cid in ids[page*50:(page+1)*50]:
            card=self.col.get_card(cid);note=card.note();q=card.render_output().question_text
            plain=self.col._backend.strip_html(text=re.sub(r"\[\[type:[^\]]+\]\]","",q),mode=card_rendering_pb2.StripHtmlRequest.NORMAL)
            queue=int(card.queue)
            status={-1:"Pausiert",-2:"Ausgeblendet",-3:"Ausgeblendet",0:"Neu",1:"Lernschritt",3:"Lernschritt"}.get(queue,"Fällig" if int(card.due)<=self.col.sched.today else "Geplant")
            out.append({"id":str(cid),"note_id":str(note.id),"deck":self.col.decks.name(card.did),"question":plain[:600] or "Medienkarte","type":note.note_type()["name"],"status":status,"suspended":queue==-1})
        return {"deck_id":str(did),"deck":d["name"],"cards":out,"total":len(ids),"page":page,"query":query}
    def note_fields(self,cid):
        card=self.col.get_card(int(cid));note=card.note()
        return {"card_id":str(cid),"note_id":str(note.id),"type":note.note_type()["name"],"fields":[{"name":k,"value":v} for k,v in note.items()],"tags":" ".join(note.tags),"siblings":len(note.cards())}
    def edit_note(self,cid,fields,tags):
        if self.pending:raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")
        card=self.col.get_card(int(cid));note=card.note()
        if not isinstance(fields,dict) or set(fields)!=set(dict(note.items())):raise ValueError("Die Notizfelder haben sich geändert. Bitte erneut öffnen.")
        for k,v in fields.items():
            if not isinstance(v,str) or len(v)>1000000:raise ValueError("Ungültiges oder zu großes Notizfeld.")
            note[k]=v
        note.tags=str(tags).split()
        self.col.update_note(note)
        return {"message":"Notiz gespeichert. Bestehende Kartentermine und Lernverläufe bleiben erhalten."}
    def suspend_card(self,cid,suspend):
        if self.pending:raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")
        cid=int(cid);self.col.get_card(cid)
        if suspend:self.col.sched.suspend_cards([cid])
        else:self.col.sched.unsuspend_cards([cid])
        return {"message":"Karte pausiert." if suspend else "Karte wieder aktiviert."}
    def config(self,did,retention=None,new_limit=None,optimize=False):
        did=int(did);d=self.exists(did)
        if d.get("dyn"):raise ValueError("Gefilterte Stapel besitzen keine eigenen FSRS-Optionen. Bitte den ursprünglichen Stapel verwenden.")
        cfg=self.col.decks.get_deck_configs_for_update(did)
        preset=self.col.decks.config_dict_for_deck_id(did)
        def current():
            c=self.col.decks.get_deck_configs_for_update(did);p=self.col.decks.config_dict_for_deck_id(did);l=c.current_deck.limits
            return {"retention":round(float(l.desired_retention if l.HasField("desired_retention") else p.get("desiredRetention",.9)),6),"new_limit":int(l.new if l.HasField("new") else p["new"]["perDay"]),"new_limit_today":int(l.new_today) if l.new_today_active and l.HasField("new_today") else None,"preset":p.get("name",""),"review_limit_today":int(l.review_today) if l.review_today_active and l.HasField("review_today") else None}
        if retention is None and not optimize:return current()
        if self.pending:raise ValueError("Bitte die Lernsitzung zuerst pausieren.")
        if optimize:
            name=d["name"].replace("\\","\\\\").replace('"','\\"')
            ignored=preset.get("ignoreRevlogsBeforeDate") or ""
            try:
                from datetime import datetime
                ignore_ms=int(datetime.fromisoformat(ignored).timestamp()*1000) if ignored else 0
            except ValueError:ignore_ms=0
            response=self.col._backend.compute_fsrs_params(search='deck:"'+name+'"',current_params=preset.get("fsrsParams6",[]),ignore_revlogs_before_ms=ignore_ms,num_of_relearning_steps=len(preset.get("lapse",{}).get("delays",[])),health_check=cfg.fsrs_health_check)
            params=list(response.params)
            if not params or not response.fsrs_items:raise ValueError("Noch nicht genügend verwertbare Wiederholungen für eine persönliche FSRS-Optimierung. Die bisherigen Parameter bleiben erhalten.")
            if cfg.fsrs_health_check and not response.health_check_passed:raise ValueError("Ankis FSRS-Gesundheitsprüfung war nicht erfolgreich. Bisherige Gewichte bleiben erhalten.")
            if len(params)!=21 or not all(__import__('math').isfinite(x) for x in params):raise ValueError("Die Engine konnte keine gültigen Parameter ermitteln. Die bisherigen Parameter bleiben erhalten.")
            preset["fsrsParams6"]=params
            # A private preset prevents optimization of a seminar from affecting other decks.
            if preset["name"]!="Day by Day · "+str(did):
                preset=self.col.decks.add_config("Day by Day · "+str(did),clone_from=preset)
                d=self.col.decks.get(did);self.col.decks.set_config_id_for_deck_dict(d,preset["id"]);self.col.decks.update(d)
            else:self.col.decks.update_config(preset)
            return {**current(),"message":f"Ankis FSRS-Optimierung abgeschlossen ({response.fsrs_items} verwertbare Trainingsbeispiele)."}
        retention=float(retention);new_limit=int(new_limit)
        if not .70<=retention<=.99 or not 0<=new_limit<=9999:raise ValueError("Ungültige Einstellungen.")
        limits=cfg.current_deck.limits
        limits.desired_retention=retention;limits.new=new_limit
        # The official per-deck overrides keep the shared preset and child's
        # overrides unchanged, including temporary daily limits.
        self.col._backend.update_deck_configs(target_deck_id=did,configs=[y.config for y in cfg.all_config],removed_config_ids=[],mode=0,card_state_customizer=cfg.card_state_customizer,limits=limits,new_cards_ignore_review_limit=cfg.new_cards_ignore_review_limit,fsrs=cfg.fsrs,apply_all_parent_limits=cfg.apply_all_parent_limits,fsrs_reschedule=False,fsrs_health_check=cfg.fsrs_health_check)
        return {**current(),"message":"Einstellungen für diesen Stapel gespeichert."}

def import_bundled_deck(engine, package):
    """Import the optional user-supplied deck exactly once into the existing collection."""
    if not package.is_file():return None
    raw=package.read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    marker=engine.path/("imported-apkg-"+digest+".json")
    if marker.is_file():return None
    result=engine.import_package(raw)
    stats=result["import_summary"]
    if stats["missing"] or stats["conflicting"]:
        raise ValueError(result["message"])
    # Import completed first. A failed/interrupted marker write can only cause
    # a duplicate-safe reimport, not a replacement of the collection.
    tmp=marker.with_suffix(".tmp")
    tmp.write_text(json.dumps({"sha256":digest,"summary":stats},ensure_ascii=False),encoding="utf-8")
    tmp.replace(marker)
    return result

def open_engine(data):
    """Eigene Lern-Engine (Standard). Beim ersten Start wird die bisherige Anki-Sammlung
    einmalig übernommen; die Anki-Datei selbst bleibt unverändert liegen.
    Notfall: Datei lernstand/ANKI-MODUS anlegen -> wieder mit der Anki-Sammlung lernen."""
    from lernengine import LernEngine, create_empty_store
    from lerneditor import LernNoteEditor
    own=data/"lernstand"/"lernstand.sqlite3"
    if (data/"lernstand"/"ANKI-MODUS").exists() and (data/"collection.anki2").exists():
        engine=Engine(data);return engine,NoteEditor(engine,SafeCard)
    if not own.exists():
        data.mkdir(parents=True,exist_ok=True)
        if (data/"collection.anki2").exists():
            from anki_bruecke import migrate
            lock=(data/".day-by-day-engine.lock").open("a+")
            try:
                fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Day by Day läuft bereits. Bitte das bestehende Fenster verwenden.")
            try:
                # Sicherheitskopie der Anki-Sammlung vor der Übernahme
                safe=data/"backups"/("vor-uebernahme-"+time.strftime("%Y-%m-%d-%H%M%S"));safe.mkdir(parents=True,exist_ok=True)
                for f in data.glob("collection.anki2*"):shutil.copy2(f,safe/f.name)
                staging=data/"lernstand-uebernahme"
                shutil.rmtree(staging,ignore_errors=True)
                report=migrate(data,staging)
                report["geprueft"]=verify_migration(data,staging/"lernstand")
                if not all(report["geprueft"].values()):
                    raise RuntimeError("Die Übernahme der Anki-Sammlung war nicht vollständig. Es wurde nichts verändert: "+json.dumps(report["geprueft"]))
                (staging/"lernstand"/"uebernahme.json").write_text(json.dumps(report,ensure_ascii=False,indent=1),encoding="utf-8")
                (staging/"lernstand").rename(data/"lernstand");shutil.rmtree(staging,ignore_errors=True)
            finally:
                lock.close()
        else:
            create_empty_store(data)
    engine=LernEngine(data);engine.sanitizer_cls=SafeCard
    return engine,LernNoteEditor(engine,SafeCard)

def verify_migration(data,folder):
    """Zählt Karten, Notizen, Verlauf und Medien in beiden Datenbeständen nach."""
    import sqlite3 as sq
    a=sq.connect(f"file:{data/'collection.anki2'}?mode=ro",uri=True);b=sq.connect(folder/"lernstand.sqlite3")
    try:
        out={}
        for name,qa,qb in (("Karten","select count(),coalesce(sum(id),0),coalesce(sum(due+ivl+reps+lapses),0) from cards","select count(),coalesce(sum(id),0),coalesce(sum(due+ivl+reps+lapses),0) from cards"),
                           ("Notizen","select count(),coalesce(sum(id),0) from notes","select count(),coalesce(sum(id),0) from notes"),
                           ("Verlauf","select count(),coalesce(sum(id),0),coalesce(sum(ease+ivl),0) from revlog","select count(),coalesce(sum(id),0),coalesce(sum(ease+ivl),0) from revlog")):
            out[name]=a.execute(qa).fetchone()==b.execute(qb).fetchone()
        media_a=sorted(p.name for p in (data/"collection.media").iterdir()) if (data/"collection.media").is_dir() else []
        media_b=sorted(p.name for p in (folder/"medien").iterdir())
        out["Medien"]=media_a==media_b
        return out
    finally:
        a.close();b.close()

def serve(args):
    import os, time
    if args.parent_pid is not None:
        import threading, signal
        if args.parent_pid!=os.getppid():raise RuntimeError("Die native App ist nicht mehr aktiv.")
        def watch_parent():
            while True:
                time.sleep(2)
                if os.getppid()!=args.parent_pid:
                    os.kill(os.getpid(),signal.SIGINT)
                    return
        threading.Thread(target=watch_parent,daemon=True,name="native-parent-watchdog").start()
    engine,editor=open_engine(Path(args.data).expanduser())
    docs=DocumentsStore(engine.path/"module-dokumente.sqlite3")
    from chatgpt_plan import ChatGPTPlan
    exams=ExamStore(engine.path/"pruefungstraining.sqlite3",docs,plan=ChatGPTPlan(engine.path))
    planner=PlannerStore(engine.path/"planer.sqlite3")
    from backup_manager import BackupManager
    backups=BackupManager(engine,planner,docs,exams)
    startup_message=""
    def save_workspace(d):
        exams.validate_workspace(d["tree"])
        return docs.save(d["tree"],d["revision"])
    # Clean edition: no bundled collection is ever imported automatically.
    token=secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def send_bytes(self,payload,code=200,ct="application/json",extra=None):
            self.send_response(code);self.send_header("Content-Type",ct);self.send_header("Content-Length",str(len(payload)));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
            for k,v in (extra or {}).items():self.send_header(k,v)
            self.end_headers();self.wfile.write(payload)
        def json(self,data,code=200): self.send_bytes(json.dumps(data,ensure_ascii=False).encode(),code)
        def local_host(self):
            return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
        def do_GET(self):
            if not self.local_host():return self.json({"error":"Nur lokale Adresse erlaubt."},403)
            path=urlsplit(self.path).path
            if path=="/":
                content=(ROOT/"day-by-day-funktionsvorschau-v37.html").read_text().replace(" · Vorschau</span>"," · lokal</span>",1)
                content=content.replace("<head>","<head><meta name=\"day-by-day-engine-token\" content=\""+token+"\">",1)
                return self.send_bytes(content.encode(),ct="text/html; charset=utf-8",extra={"Referrer-Policy":"no-referrer","X-Frame-Options":"DENY"})
            if path=="/vendor/mathjax.js":
                f=ROOT/"vendor"/"mathjax-tex-svg.js"
                if f.is_file():return self.send_bytes(f.read_bytes(),ct="application/javascript; charset=utf-8",extra={"Cache-Control":"max-age=86400"})
            if path.startswith("/hintergruende/"):
                name=path[len("/hintergruende/"):]
                if name.endswith("-klein.jpg") and name[:-10] in HOME_BG_LIBRARY:
                    f=ROOT/"hintergruende"/name
                    if f.is_file():return self.send_bytes(f.read_bytes(),ct="image/jpeg",extra={"Cache-Control":"max-age=86400"})
            prefix=f"/media/{engine.media_token}/"
            if path.startswith(prefix):
                name=unquote(path[len(prefix):])
                if engine.valid_media_name(name):
                    root=Path(engine.col.media.dir()).resolve();f=(root/name).resolve()
                    if f.parent==root and f.is_file() and f.stat().st_size<=100*1024*1024:
                        ct=mimetypes.guess_type(name)[0] or "application/octet-stream"
                        return self.send_bytes(f.read_bytes(),ct=ct,extra={"Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; sandbox","Cross-Origin-Resource-Policy":"cross-origin"})
            return self.json({"error":"Nicht gefunden."},404)
        def do_POST(self):
            expected=f"http://127.0.0.1:{self.server.server_port}"
            if not self.local_host() or self.headers.get("Origin")!=expected or not secrets.compare_digest(self.headers.get("X-DaybyDay-Token",""),token):return self.json({"error":"Lokale Sitzung ungültig. Bitte neu laden."},403)
            try:
                size=int(self.headers.get("Content-Length","0"));path=urlsplit(self.path).path
                if size<0 or size>(MAX_IMPORT if path=="/api/import" else MAX_DOCUMENT if path=="/api/document-upload" else MAX_AUDIO if path=="/api/exam-transcribe" else 60*1024*1024):raise ValueError("Datei zu groß.")
                body=self.rfile.read(size)
                if path=="/api/home-bg-upload":return self.json(home_bg_save(engine.path,body))
                if path=="/api/exam-transcribe":
                    meta={k:v[0] for k,v in parse_qs(urlsplit(self.path).query,keep_blank_values=True).items()}
                    return self.json(exams.transcribe(meta.get("id"),int(meta.get("index","-1")),meta.get("format",""),body,meta.get("consent")=="true"))
                if path=="/api/document-upload":
                    meta={k:v[0] for k,v in parse_qs(urlsplit(self.path).query,keep_blank_values=True).items()}
                    return self.json(docs.upload(meta,body))
                if path=="/api/document-backup":
                    with tempfile.TemporaryFile() as out:
                        docs.backup(out);length=out.tell();out.seek(0)
                        self.send_response(200);self.send_header("Content-Type","application/zip");self.send_header("Content-Length",str(length));self.send_header("Cache-Control","no-store");self.send_header("Content-Disposition","attachment; filename=Day-by-Day-Dokumente.zip");self.send_header("X-Content-Type-Options","nosniff");self.end_headers();shutil.copyfileobj(out,self.wfile)
                    return
                if path=="/api/document-read":
                    name,mime,raw=docs.read(json.loads(body)["id"])
                    return self.send_bytes(raw,ct="application/octet-stream",extra={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(name,safe="")})
                if path=="/api/export":
                    data=json.loads(body or b"{}")
                    return self.send_bytes(engine.export_package(data.get("deck_id"),data.get("with_scheduling",True) is True),ct="application/zip",extra={"Content-Disposition":"attachment; filename=Day-by-Day.apkg"})
                if path=="/api/import":result=engine.import_package(body)
                else:
                    d=json.loads(body or b"{}")
                    ops={"/api/backup-all":lambda:backups.create(),"/api/backup-settings":lambda:backups.status(),"/api/backup-config":lambda:backups.configure(d),"/api/editor-catalog":lambda:editor.catalog(),"/api/editor-read":lambda:editor.read(d["card_id"]),"/api/editor-upload":lambda:editor.upload(d),"/api/editor-preview":lambda:editor.preview(d),"/api/editor-save":lambda:editor.save(d),"/api/zotero-collections":lambda:zotero_collections(),"/api/zotero-bibliography":lambda:zotero_bibliography(d.get("collection"),d.get("style") or "apa"),"/api/zotero-styles":lambda:{"styles":[{"id":k,"label":v} for k,v in __import__("zotero_bridge").STYLES.items()]},"/api/planner-get":lambda:planner.get(),"/api/planner-save":lambda:planner.save(d["planner"],d["revision"]),"/api/exam-settings":lambda:exams.settings(),"/api/exam-connect":lambda:exams.connect(d["key"],d["model"]),"/api/exam-disconnect":lambda:exams.disconnect(),"/api/exam-chatgpt-signin":lambda:exams.chatgpt_signin(),"/api/exam-chatgpt-cancel":lambda:exams.chatgpt_cancel(),"/api/exam-chatgpt-signout":lambda:exams.chatgpt_signout(),"/api/exam-chatgpt-model":lambda:exams.chatgpt_model(d.get("model")),"/api/exam-check":lambda:exams.check_connection(),"/api/exam-prompt":lambda:exams.prompt(d),"/api/exam-create":lambda:exams.create(d),"/api/update-check":lambda:update_check(bool(d.get("force"))),"/api/home-bg-get":lambda:home_bg_get(engine.path),"/api/home-bg-remove":lambda:home_bg_remove(engine.path),"/api/home-bg-library":lambda:home_bg_library(),"/api/focus-music":lambda:focus_music(str(d.get("action","")),d.get("uri",""),resume=d.get("resume") is True),"/api/document-thumb":lambda:document_thumb(docs,engine.path/".dokument-vorschau",d.get("id"),d.get("size",480)),"/api/document-open-external":lambda:document_open_external(docs,d.get("id")),"/api/document-preview-file":lambda:document_preview_file(docs,d.get("id")),"/api/home-bg-preset":lambda:home_bg_preset(engine.path,str(d.get("name",""))),"/api/cards-suggest":lambda:exams.cards_suggest(d),"/api/cards-prompt":lambda:exams.card_prompt(d),"/api/exam-list":lambda:exams.list(d["module_id"],d.get("course_id","")),"/api/exam-get":lambda:exams.public(exams.get(d["id"])),"/api/exam-answer":lambda:exams.answer(d),"/api/exam-delete":lambda:exams.delete(d["id"]),"/api/workspace-get":lambda:docs.get(),"/api/workspace-save":lambda:save_workspace(d),"/api/document-update":lambda:docs.update(d),"/api/document-remove":lambda:docs.remove(d["id"]),"/api/list":lambda:{**engine.deck_list(),**({"message":startup_message} if startup_message else {})},"/api/start":lambda:engine.start(d["deck_id"],d.get("extra") or ()) if d.get("extra") else engine.start(d["deck_id"]),"/api/next":lambda:engine.next(),"/api/undo-answer":lambda:engine.undo_answer(),"/api/review-hold":lambda:engine.review_hold(d["token"],d.get("action")),"/api/answer":lambda:engine.answer(d["token"],d["rating"]),"/api/pause":lambda:engine.pause(),"/api/deck":lambda:engine.create_deck(d["name"]),"/api/deck-rename":lambda:engine.rename_deck(d["deck_id"],d["name"],d.get("parent"),d.get("merge") is True),"/api/deck-delete":lambda:engine.delete_deck(d["deck_id"],d.get("confirmed")),"/api/deck-reset":lambda:engine.reset_deck(d["deck_id"],d.get("confirmed")),"/api/deck-dissolve":lambda:engine.dissolve_deck(d["deck_id"],d.get("confirmed")),"/api/review-editor-catalog":lambda:editor.catalog(read_only=True),"/api/review-editor-save":lambda:editor.review_save(d),"/api/review-editor-preview":lambda:editor.review_preview(d),"/api/note":lambda:engine.add_note(d),"/api/history":lambda:engine.history(d["card_id"]),"/api/import-text":lambda:engine.import_text(d),"/api/cards":lambda:engine.card_list(d["deck_id"],d.get("query",""),d.get("page",0),d["status"]) if d.get("status") not in (None,"","all") else engine.card_list(d["deck_id"],d.get("query",""),d.get("page",0)),"/api/card-preview":lambda:engine.card_preview(d["card_id"]),"/api/note-fields":lambda:engine.note_fields(d["card_id"]),"/api/edit-note":lambda:engine.edit_note(d["card_id"],d["fields"],d.get("tags","")),"/api/suspend":lambda:engine.suspend_card(d["card_id"],bool(d.get("suspend"))),"/api/compare":lambda:engine.compare_typed(d["token"],d.get("provided","")),"/api/config":lambda:engine.config(d["deck_id"],d.get("retention"),d.get("new_limit"),bool(d.get("optimize")))}
                    if path not in ops:return self.json({"error":"Nicht gefunden."},404)
                    result=ops[path]()
                self.json(result)
            except Exception as exc:
                self.json({"error":str(exc) or type(exc).__name__},400)
    httpd=HTTPServer(("127.0.0.1",args.port),Handler)
    url=f"http://127.0.0.1:{httpd.server_port}"
    print(f"Day by Day · Anki {version('anki')} · FSRS\n{url}\nDaten: {engine.path}\nZum Beenden dieses Fenster offen lassen, dann Strg+C.",flush=True)
    if not args.no_browser:webbrowser.open(url)
    httpd.timeout=2
    try:
        while True:
            httpd.handle_request()
            backups.tick()
    except KeyboardInterrupt:pass
    finally:
        httpd.server_close();planner.close();exams.close();docs.close();engine.col.close();engine.lock.close()
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--data",default=str(Path.home()/ "Library/Application Support/Day by Day Neustart/AnkiEngine"))
    p.add_argument("--parent-pid",type=int,default=None);p.add_argument("--port",type=int,default=0);p.add_argument("--no-browser",action="store_true");p.add_argument("--no-seed",action="store_true",help="Kompatibilitätsoption: diese Version importiert niemals automatisch");serve(p.parse_args())
