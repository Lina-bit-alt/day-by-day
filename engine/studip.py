"""Stud.IP-Anbindung – vorerst NICHT in der App eingebunden (auf Wunsch zurückgestellt, Dez. 2026).
Wieder einbinden: Routen in server.py, Oberfläche, Bau-Skripte, Sicherung.

Ursprünglich V38.1: liest Veranstaltungen, Dateien, Termine und Ankündigungen über die JSON:API.

- Nur lesend. Day by Day ändert in Stud.IP nichts.
- Anmeldung mit Benutzername und Passwort (HTTP Basic über HTTPS). Das Passwort liegt im macOS-Schlüsselbund,
  nie in den Planerdaten, nie in Sicherungen und nie in Protokollen.
- Verknüpfungen (Stud.IP-Kurs → Modul/Veranstaltung) und der Stand des Abgleichs liegen in „studip.json“.
- Dateien landen als normale Dokumente in der Modulablage; vom Nutzer gelöschte Dateien werden nicht erneut geholt.
"""
from __future__ import annotations
import base64, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

CONFIG = "studip.json"
KEYCHAIN_SERVICE = "Day by Day · Stud.IP"
MAX_FILE = 50 * 1024 * 1024
FOLDER_CATEGORIES = (("folie", "Vorlesungsfolien"), ("vorlesung", "Vorlesungsfolien"), ("präsentation", "Vorlesungsfolien"),
                     ("slides", "Vorlesungsfolien"), ("skript", "Skripte"), ("literatur", "Literatur"), ("texte", "Literatur"),
                     ("reader", "Literatur"), ("paper", "Literatur"), ("notiz", "Notizen"), ("mitschrift", "Notizen"))


class StudipError(ValueError):
    pass


def clean_base(url: str) -> str:
    url = str(url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise StudipError("Bitte die Stud.IP-Adresse mit https:// angeben, z. B. https://elearning.uni-bremen.de")
    path = re.sub(r"/(index\.php|dispatch\.php.*|jsonapi\.php.*)?$", "", p.path.rstrip("/"))
    return f"https://{p.netloc}{path}"


def parse_time(value):
    """Stud.IP liefert ISO-8601-Zeiten oder Unix-Sekunden. Ergebnis: Millisekunden oder None."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return int(value * 1000) if value < 10**11 else int(value)
    try:
        s = str(value).strip().replace("Z", "+00:00")
        if re.fullmatch(r"\d+", s):
            return parse_time(int(s))
        d = datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return int(d.timestamp() * 1000)
    except Exception:
        return None


def strip_html(text, limit=4000):
    text = re.sub(r"<(br|/p|/div|/li)[^>]*>", "\n", str(text or ""), flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"').replace("&#039;", "'"))
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()
    return text[:limit]


# ---- Passwort im macOS-Schlüsselbund (über /usr/bin/security, Passwort nie als Programmargument)
class Keychain:
    tool = "/usr/bin/security"

    def __init__(self):
        self.memory = {}

    def available(self):
        return sys.platform == "darwin" and Path(self.tool).exists()

    @staticmethod
    def _quote(v):
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'

    def set(self, account, secret):
        if not self.available():
            self.memory[account] = secret
            return
        cmd = f"add-generic-password -U -a {self._quote(account)} -s {self._quote(KEYCHAIN_SERVICE)} -w {self._quote(secret)}\n"
        r = subprocess.run([self.tool, "-i"], input=cmd, text=True, capture_output=True, timeout=20)
        if r.returncode != 0 or "error" in (r.stderr or "").lower():
            raise StudipError("Das Passwort konnte nicht im Schlüsselbund gespeichert werden.")

    def get(self, account):
        if not self.available():
            return self.memory.get(account)
        r = subprocess.run([self.tool, "find-generic-password", "-a", account, "-s", KEYCHAIN_SERVICE, "-w"],
                           capture_output=True, text=True, timeout=20)
        return r.stdout.rstrip("\n") if r.returncode == 0 else None

    def delete(self, account):
        self.memory.pop(account, None)
        if self.available():
            subprocess.run([self.tool, "delete-generic-password", "-a", account, "-s", KEYCHAIN_SERVICE],
                           capture_output=True, timeout=20)


class Client:
    def __init__(self, base, username, password, opener=None, timeout=30):
        self.base = clean_base(base)
        self.auth = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
        self.opener = opener or urllib.request.build_opener()
        self.timeout = timeout

    def _request(self, path, raw=False, limit=None):
        url = path if path.startswith("https://") else self.base + "/jsonapi.php/v1" + path
        if urllib.parse.urlsplit(url).netloc != urllib.parse.urlsplit(self.base).netloc:
            raise StudipError("Unerwartete Adresse in der Antwort von Stud.IP.")
        req = urllib.request.Request(url, headers={"Authorization": self.auth, "Accept": "*/*" if raw else "application/vnd.api+json",
                                                   "User-Agent": "DayByDay"})
        try:
            with self.opener.open(req, timeout=self.timeout) as res:
                if raw:
                    data = res.read((limit or MAX_FILE) + 1)
                    if len(data) > (limit or MAX_FILE):
                        raise StudipError("Datei ist größer als 50 MB.")
                    return data
                return json.loads(res.read(20 * 1024 * 1024).decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise StudipError("Stud.IP hat die Anmeldung abgelehnt. Prüfe Benutzername (vorderer Teil deiner Uni-Mail) und Passwort.")
            if e.code == 403:
                raise StudipError("Kein Zugriff (Stud.IP meldet 403).")
            if e.code == 404:
                raise StudipError("Nicht gefunden (Stud.IP meldet 404).")
            raise StudipError(f"Stud.IP antwortet mit Fehler {e.code}.")
        except urllib.error.URLError as e:
            raise StudipError("Stud.IP ist nicht erreichbar. Bist du online (ggf. per VPN der Uni)?")
        except (TimeoutError, OSError):
            raise StudipError("Stud.IP antwortet nicht rechtzeitig.")

    def get(self, path):
        return self._request(path)

    def items(self, path, max_pages=30):
        sep = "&" if "?" in path else "?"
        out, offset = [], 0
        for _ in range(max_pages):
            doc = self.get(f"{path}{sep}page[offset]={offset}&page[limit]=100")
            data = doc.get("data") or []
            out.extend(data if isinstance(data, list) else [data])
            total = ((doc.get("meta") or {}).get("page") or {}).get("total")
            offset += len(data)
            if not data or (total is not None and offset >= int(total)) or (total is None and not (doc.get("links") or {}).get("next")):
                break
        return out

    def content(self, file_ref_id):
        return self._request(f"/file-refs/{urllib.parse.quote(file_ref_id)}/content", raw=True)


def rel_id(obj, name):
    d = ((obj.get("relationships") or {}).get(name) or {}).get("data")
    return d.get("id") if isinstance(d, dict) else None


class StudipSync:
    def __init__(self, data_dir, documents_factory, keychain=None, opener=None):
        self.dir = Path(data_dir)
        self.path = self.dir / CONFIG
        self.documents_factory = documents_factory   # liefert eine eigene DocumentsStore-Verbindung (für den Hintergrund)
        self.keychain = keychain or Keychain()
        self.opener = opener
        self.lock = threading.Lock()
        self.thread = None
        self.progress = {"running": False, "step": "", "done": 0, "total": 0}

    # -- Konfiguration
    def load(self):
        try:
            c = json.loads(self.path.read_text(encoding="utf-8"))
            return c if isinstance(c, dict) else {}
        except Exception:
            return {}

    def save(self, c):
        tmp = self.path.with_name(".tmp-" + CONFIG)
        tmp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def client(self, c=None):
        c = c or self.load()
        if not c.get("username") or not c.get("base"):
            raise StudipError("Stud.IP ist noch nicht verbunden.")
        pw = self.keychain.get(c["username"] + "@" + c["base"])
        if not pw:
            raise StudipError("Das Stud.IP-Passwort fehlt. Bitte in den Einstellungen neu verbinden.")
        return Client(c["base"], c["username"], pw, self.opener)

    def status(self):
        c = self.load()
        with self.lock:
            prog = dict(self.progress)
        return {"connected": bool(c.get("username")), "base": c.get("base", ""), "username": c.get("username", ""),
                "name": c.get("name", ""), "links": c.get("links", {}), "last_sync": c.get("last_sync"),
                "last_error": c.get("last_error", ""), "events": c.get("events", []), "news": c.get("news", []),
                "new_files": c.get("new_files", []), "keychain": self.keychain.available(), "progress": prog}

    # -- Verbinden / Trennen
    def connect(self, base, username, password):
        base = clean_base(base)
        username = str(username or "").strip()
        if not re.fullmatch(r"[^\s:@/]{1,80}", username):
            raise StudipError("Bitte den Benutzernamen ohne @uni-… angeben (vorderer Teil der Uni-Mail).")
        if not password or len(password) > 500:
            raise StudipError("Bitte das Passwort eingeben.")
        me = Client(base, username, password, self.opener).get("/users/me").get("data") or {}
        if not me.get("id"):
            raise StudipError("Stud.IP hat keine Nutzerdaten geliefert.")
        a = me.get("attributes") or {}
        self.keychain.set(username + "@" + base, password)
        c = self.load()
        if c.get("base") != base or c.get("username") != username:
            c = {}
        c.update(base=base, username=username, user_id=me["id"],
                 name=a.get("formatted-name") or " ".join(x for x in (a.get("given-name"), a.get("family-name")) if x) or username,
                 last_error="")
        self.save(c)
        return self.status()

    def disconnect(self):
        c = self.load()
        if c.get("username"):
            self.keychain.delete(c["username"] + "@" + c.get("base", ""))
        if self.path.exists():
            self.path.unlink()
        return self.status()

    # -- Veranstaltungen
    def courses(self):
        c = self.load()
        cl = self.client(c)
        sems = {s["id"]: s.get("attributes") or {} for s in cl.items("/semesters")}
        now = time.time() * 1000

        def sem_range(i):
            a = sems.get(i) or {}
            return parse_time(a.get("start")), parse_time(a.get("end")), a.get("title", "")

        current = next((i for i in sems if (sem_range(i)[0] or 0) <= now <= (sem_range(i)[1] or 0)), None)
        nxt = sorted((i for i in sems if (sem_range(i)[0] or 0) > now), key=lambda i: sem_range(i)[0] or 0)
        wanted = [x for x in (current, nxt[0] if nxt else None) if x]
        out = []
        for co in cl.items(f"/users/{urllib.parse.quote(c['user_id'])}/courses"):
            a = co.get("attributes") or {}
            start, end = rel_id(co, "start-semester"), rel_id(co, "end-semester")
            s0 = sem_range(start)[0] if start else None
            e1 = sem_range(end)[1] if end else None
            in_sem = [w for w in wanted if (s0 is None or s0 <= (sem_range(w)[1] or 0)) and (end is None or (e1 or 0) >= (sem_range(w)[0] or 0))]
            out.append({"id": co["id"], "title": a.get("title", "Veranstaltung"), "subtitle": a.get("subtitle") or "",
                        "number": a.get("course-number") or "", "kind": str(a.get("course-type") or ""),
                        "semester": sem_range(in_sem[0])[2] if in_sem else (sem_range(start)[2] if start else ""),
                        "current": bool(in_sem), "link": (c.get("links") or {}).get(co["id"])})
        out.sort(key=lambda x: (not x["current"], x["title"].lower()))
        return {"courses": out, "semester": sem_range(current)[2] if current else ""}

    def link(self, links):
        c = self.load()
        if not c.get("username"):
            raise StudipError("Stud.IP ist noch nicht verbunden.")
        new = {}
        for x in links if isinstance(links, list) else []:
            sid = str(x.get("studip_id", ""))
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid) or not x.get("module_id"):
                continue
            new[sid] = {"module_id": str(x["module_id"]), "course_id": str(x.get("course_id") or ""),
                        "title": str(x.get("title") or "")[:255]}
        c["links"] = new
        self.save(c)
        return self.status()

    # -- Abgleich (im Hintergrund)
    def start_sync(self):
        with self.lock:
            if self.progress["running"]:
                return self.status()
            self.progress = {"running": True, "step": "Starte …", "done": 0, "total": 0}
        self.thread = threading.Thread(target=self._sync_thread, daemon=True)
        self.thread.start()
        return self.status()

    def _step(self, step, done=None, total=None):
        with self.lock:
            self.progress["step"] = step
            if done is not None:
                self.progress["done"] = done
            if total is not None:
                self.progress["total"] = total

    def _sync_thread(self):
        docs = None
        try:
            docs = self.documents_factory()
            self.sync(docs)
        except Exception as e:
            c = self.load()
            c["last_error"] = str(e) if isinstance(e, StudipError) else "Der Abgleich mit Stud.IP ist fehlgeschlagen."
            self.save(c)
        finally:
            if docs is not None:
                try:
                    docs.close()
                except Exception:
                    pass
            with self.lock:
                self.progress["running"] = False

    def sync(self, docs):
        c = self.load()
        cl = self.client(c)
        links = c.get("links") or {}
        files = c.get("files") or {}
        known_docs = {d["id"] for d in docs.list()}
        now = time.time() * 1000
        events, news, new_files, errors = [], [], [], []
        total = len(links)
        for n, (sid, ln) in enumerate(links.items()):
            title = ln.get("title") or "Veranstaltung"
            self._step(f"{title}: Termine und Ankündigungen", n, total)
            q = urllib.parse.quote(sid)
            try:
                for ev in cl.items(f"/courses/{q}/events", max_pages=10):
                    a = ev.get("attributes") or {}
                    s, e = parse_time(a.get("start")), parse_time(a.get("end"))
                    if not s or s < now - 31 * 86400000 or s > now + 200 * 86400000:
                        continue
                    if a.get("is-cancelled") or a.get("canceled") or a.get("cancelled"):
                        continue
                    room = a.get("location") or a.get("room") or ""
                    events.append({"id": "studip-" + str(ev.get("id")), "title": (a.get("title") or title)[:200],
                                   "course": title[:200], "start": s, "end": e or s, "allDay": False,
                                   "location": str(room)[:200], "calendar": "Stud.IP", "calendarId": "studip", "studip": sid})
            except StudipError as err:
                errors.append(f"{title}: Termine – {err}")
            try:
                for nw in cl.items(f"/courses/{q}/news", max_pages=3):
                    a = nw.get("attributes") or {}
                    when = parse_time(a.get("publication-start")) or parse_time(a.get("mkdate")) or now
                    if when < now - 60 * 86400000:
                        continue
                    news.append({"id": str(nw.get("id")), "title": strip_html(a.get("title"), 200), "text": strip_html(a.get("content")),
                                 "date": when, "course": title[:200], "studip": sid})
            except StudipError as err:
                errors.append(f"{title}: Ankündigungen – {err}")
            # Dateien
            self._step(f"{title}: Dateien", n, total)
            try:
                folders = {f.get("id"): (f.get("attributes") or {}).get("name", "") for f in cl.items(f"/courses/{q}/folders", max_pages=10)}
                refs = cl.items(f"/courses/{q}/file-refs", max_pages=20)
            except StudipError as err:
                errors.append(f"{title}: Dateien – {err}")
                continue
            for ref in refs:
                rid = str(ref.get("id"))
                a = ref.get("attributes") or {}
                name = str(a.get("name") or "Datei")
                changed = parse_time(a.get("chdate")) or parse_time(a.get("mkdate")) or 0
                size = int(a.get("filesize") or 0)
                prev = files.get(rid)
                if prev:
                    if prev.get("doc") and prev["doc"] not in known_docs:
                        continue  # in Day by Day gelöscht: nicht erneut holen
                    if (prev.get("changed") or 0) >= changed:
                        continue
                if size > MAX_FILE:
                    errors.append(f"{name}: größer als 50 MB, übersprungen")
                    files[rid] = {"doc": "", "changed": changed, "skipped": "size"}
                    continue
                folder = folders.get(rel_id(ref, "parent"), "") or ""
                cat = next((v for k, v in FOLDER_CATEGORIES if k in (folder + " " + name).lower()), "Sonstiges")
                try:
                    from documents_store import safe_filename
                    safe_filename(name)
                except ValueError:
                    files[rid] = {"doc": "", "changed": changed, "skipped": "format"}
                    continue
                try:
                    raw = cl.content(rid)
                except StudipError as err:
                    errors.append(f"{name}: {err}")
                    continue
                if not raw:
                    continue
                try:
                    if prev and prev.get("doc") in known_docs:
                        docs.replace_content(prev["doc"], raw)
                        doc_id = prev["doc"]
                    else:
                        doc_id = docs.upload({"module_id": ln["module_id"], "course_id": ln.get("course_id", ""), "filename": name,
                                              "title": re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name)[:255] or name, "category": cat}, raw)["id"]
                        known_docs.add(doc_id)
                except ValueError as err:
                    errors.append(f"{name}: {err}")
                    continue
                files[rid] = {"doc": doc_id, "changed": changed}
                new_files.append({"doc": doc_id, "name": name, "course": title[:200], "module_id": ln["module_id"],
                                  "course_id": ln.get("course_id", ""), "date": int(now)})
                self._step(f"{title}: {name}", n, total)
                c["files"] = files
                self.save(c)
        events.sort(key=lambda x: x["start"])
        news.sort(key=lambda x: -x["date"])
        c = self.load()
        c.update(files=files, events=events[:800], news=news[:60], last_sync=int(time.time() * 1000),
                 new_files=(new_files + (c.get("new_files") or []))[:60], last_error="; ".join(errors[:6]))
        self.save(c)
        self._step("Fertig", total, total)
        return self.status()
