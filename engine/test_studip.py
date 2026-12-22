"""Stud.IP-Anbindung gegen einen nachgebauten Stud.IP-Server (HTTPS, JSON:API wie Stud.IP 5.5).

python3 test_studip.py          → automatischer Test
python3 test_studip.py --serve  → startet nur den nachgebauten Server (für Klicktests), Port 8443
"""
import base64, json, os, ssl, subprocess, sys, tempfile, threading, time
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

USER, PASSWORD = "lina", "geheim-123"
NOW = datetime.now(timezone.utc)
iso = lambda d: d.isoformat()
SEMS = [
    {"id": "sem-alt", "attributes": {"title": "SoSe 2026", "start": iso(NOW - timedelta(days=200)), "end": iso(NOW - timedelta(days=30))}},
    {"id": "sem-jetzt", "attributes": {"title": "WiSe 2026/27", "start": iso(NOW - timedelta(days=29)), "end": iso(NOW + timedelta(days=120))}},
    {"id": "sem-naechst", "attributes": {"title": "SoSe 2027", "start": iso(NOW + timedelta(days=121)), "end": iso(NOW + timedelta(days=300))}},
]
def course(i, title, sem, kind="Seminar"):
    return {"id": i, "type": "courses", "attributes": {"title": title, "subtitle": "", "course-number": "08-" + i[-3:], "course-type": kind},
            "relationships": {"start-semester": {"data": {"type": "semesters", "id": sem}}, "end-semester": {"data": {"type": "semesters", "id": sem}}}}
COURSES = [course("kurs-stat", "Statistik III: Mathematische Modelle", "sem-jetzt", "Vorlesung"),
           course("kurs-klips", "KLIPS 3 – Behandlungsleitlinien", "sem-jetzt"),
           course("kurs-alt", "Einführung Psychologie", "sem-alt", "Vorlesung")]
PDF = b"%PDF-1.4\n%Day by Day Test\n" + b"0" * 2000
STATE = {"changed": iso(NOW - timedelta(days=3))}
def files_for(cid):
    if cid != "kurs-stat":
        return [], []
    folders = [{"id": "f-top", "type": "folders", "attributes": {"name": "Allgemeiner Dateiordner"}},
               {"id": "f-folien", "type": "folders", "attributes": {"name": "Vorlesungsfolien"}}]
    refs = [{"id": "ref-1", "type": "file-refs", "attributes": {"name": "VL01 Einführung.pdf", "filesize": len(PDF), "chdate": STATE["changed"]},
             "relationships": {"parent": {"data": {"type": "folders", "id": "f-folien"}}}},
            {"id": "ref-2", "type": "file-refs", "attributes": {"name": "Literaturliste.pdf", "filesize": len(PDF), "chdate": iso(NOW - timedelta(days=9))},
             "relationships": {"parent": {"data": {"type": "folders", "id": "f-top"}}}},
            {"id": "ref-3", "type": "file-refs", "attributes": {"name": "programm.exe", "filesize": 10, "chdate": iso(NOW)},
             "relationships": {"parent": {"data": {"type": "folders", "id": "f-top"}}}},
            {"id": "ref-4", "type": "file-refs", "attributes": {"name": "Gesperrt.pdf", "filesize": 10, "chdate": iso(NOW)},
             "relationships": {"parent": {"data": {"type": "folders", "id": "f-top"}}}}]
    return folders, refs
def events_for(cid):
    if cid != "kurs-stat":
        return []
    base = NOW.replace(hour=8, minute=15, second=0, microsecond=0)
    return [{"id": f"ev-{k}", "type": "course-events", "attributes": {"title": "Vorlesung Statistik III", "start": iso(base + timedelta(days=7 * k + 1)),
             "end": iso(base + timedelta(days=7 * k + 1, hours=1, minutes=30)), "location": "GW2 B1410"}} for k in range(-1, 6)]
def news_for(cid):
    if cid == "kurs-klips":
        return [{"id": "news-1", "type": "news", "attributes": {"title": "Raumänderung am Donnerstag",
                 "content": "<p>Die Sitzung findet <b>ausnahmsweise</b> in SFG 0140 statt.</p>", "publication-start": iso(NOW - timedelta(days=1))}}]
    return []

class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body, ctype="application/vnd.api+json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def page(self, items):
        from urllib.parse import urlsplit, parse_qs
        q = parse_qs(urlsplit(self.path).query); off = int(q.get("page[offset]", ["0"])[0]); lim = int(q.get("page[limit]", ["20"])[0])
        return {"data": items[off:off + lim], "meta": {"page": {"offset": off, "limit": lim, "total": len(items)}}}
    def do_GET(self):
        if self.headers.get("Authorization") != "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode():
            return self.send(401, {"errors": [{"status": "401"}]})
        p = self.path.split("?")[0].replace("/jsonapi.php/v1", "")
        parts = p.strip("/").split("/")
        if p == "/users/me": return self.send(200, {"data": {"id": "user-lina", "type": "users", "attributes": {"formatted-name": "Lina Beispiel"}}})
        if p == "/semesters": return self.send(200, self.page(SEMS))
        if p == "/users/user-lina/courses": return self.send(200, self.page(COURSES))
        if len(parts) == 3 and parts[0] == "courses":
            cid, what = parts[1], parts[2]
            if what == "folders": return self.send(200, self.page(files_for(cid)[0]))
            if what == "file-refs": return self.send(200, self.page(files_for(cid)[1]))
            if what == "events": return self.send(200, self.page(events_for(cid)))
            if what == "news": return self.send(200, self.page(news_for(cid)))
        if len(parts) == 3 and parts[0] == "file-refs" and parts[2] == "content":
            if parts[1] == "ref-4": return self.send(403, {"errors": [{"status": "403"}]})
            return self.send(200, PDF + parts[1].encode() + STATE["changed"].encode(), "application/pdf")
        return self.send(404, {"errors": [{"status": "404"}]})

def make_cert(folder):
    key, crt = Path(folder) / "key.pem", Path(folder) / "cert.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt), "-days", "2",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
    return key, crt

def serve(port, folder):
    key, crt = make_cert(folder)
    httpd = HTTPServer(("127.0.0.1", port), Mock)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(crt, key)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, crt

if __name__ == "__main__" and "--serve" in sys.argv:
    folder = Path(tempfile.mkdtemp(prefix="studip-mock-")); httpd, crt = serve(8443, folder)
    print(f"Nachgebauter Stud.IP-Server: https://localhost:8443  Zertifikat: {crt}", flush=True)
    while True: time.sleep(3600)

if __name__ == "__main__":
    import urllib.request
    from documents_store import DocumentsStore
    from studip import StudipSync, Keychain, StudipError, clean_base, parse_time
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp); httpd, crt = serve(0, tmp); port = httpd.server_address[1]
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(crt))))
        base = f"https://localhost:{port}"
        assert clean_base("elearning.uni-bremen.de/") == "https://elearning.uni-bremen.de"
        assert clean_base("https://elearning.uni-bremen.de/dispatch.php/start") == "https://elearning.uni-bremen.de"
        for bad in ("http://elearning.uni-bremen.de", "https://user:pw@x.de", "ftp://x"):
            try: clean_base(bad); raise AssertionError(bad)
            except StudipError: pass
        assert parse_time("2026-10-01T08:00:00+02:00") and parse_time(1700000000) == 1700000000000
        docs = DocumentsStore(tmp / "module-dokumente.sqlite3"); rev, _ = docs.tree()
        docs.save({"folders": [], "modules": [{"id": "m1", "name": "WPF Statistik 3", "folder": "", "color": "lilac", "notes": "",
                   "courses": [{"id": "c1", "name": "Vorlesung", "kind": "Vorlesung", "notes": ""}]}]}, rev)
        kc = Keychain(); kc.available = lambda: False
        s = StudipSync(tmp, lambda: DocumentsStore(tmp / "module-dokumente.sqlite3"), keychain=kc, opener=opener)
        try: s.connect(base, USER, "falsch"); raise AssertionError("falsches Passwort angenommen")
        except StudipError as e: assert "abgelehnt" in str(e)
        st = s.connect(base + "/", USER, PASSWORD)
        assert st["connected"] and st["name"] == "Lina Beispiel"
        assert PASSWORD not in (tmp / "studip.json").read_text(), "Passwort darf nicht in studip.json stehen"
        cs = s.courses()
        assert cs["semester"] == "WiSe 2026/27" and [c["id"] for c in cs["courses"] if c["current"]] == ["kurs-klips", "kurs-stat"], cs
        assert not next(c for c in cs["courses"] if c["id"] == "kurs-alt")["current"]
        s.link([{"studip_id": "kurs-stat", "module_id": "m1", "course_id": "c1", "title": "Statistik III"},
                {"studip_id": "kurs-klips", "module_id": "m1", "course_id": "", "title": "KLIPS 3"},
                {"studip_id": "../böse", "module_id": "m1"}])
        assert set(s.load()["links"]) == {"kurs-stat", "kurs-klips"}
        st = s.sync(docs)
        names = sorted((d["filename"], d["category"], d["course_id"]) for d in docs.list())
        assert names == [("Literaturliste.pdf", "Literatur", "c1"), ("VL01 Einführung.pdf", "Vorlesungsfolien", "c1")], names
        assert len(st["events"]) == 7 and st["events"][0]["location"] == "GW2 B1410", st["events"]
        assert st["news"][0]["title"] == "Raumänderung am Donnerstag" and "SFG 0140" in st["news"][0]["text"] and "<" not in st["news"][0]["text"]
        assert "Gesperrt.pdf" in st["last_error"]
        # zweiter Abgleich: nichts doppelt
        s.sync(docs); assert len(docs.list()) == 2
        # Datei in Stud.IP geändert → neue Fassung ersetzt die alte
        STATE["changed"] = iso(NOW); s.sync(docs)
        d1 = next(d for d in docs.list() if d["filename"].startswith("VL01"))
        assert docs.read(d1["id"])[2].endswith(STATE["changed"].encode()) and len(docs.list()) == 2
        # vom Nutzer gelöschte Datei kommt nicht wieder
        docs.remove(d1["id"]); STATE["changed"] = iso(NOW + timedelta(seconds=5)); s.sync(docs)
        assert [d["filename"] for d in docs.list()] == ["Literaturliste.pdf"]
        # Hintergrund-Abgleich
        s.start_sync()
        for _ in range(100):
            if not s.status()["progress"]["running"]: break
            time.sleep(.05)
        assert not s.status()["progress"]["running"] and s.status()["last_sync"]
        s.disconnect(); assert not s.status()["connected"] and not kc.memory and not (tmp / "studip.json").exists()
        try: s.courses(); raise AssertionError("ohne Verbindung")
        except StudipError: pass
        docs.close(); httpd.shutdown()
    print("PASS Stud.IP: Anmeldung, Semester, Verknüpfung, Dateien mit Kategorien, Termine, Ankündigungen, Änderungen, Löschungen, Hintergrund, Trennen")
