"""V38.1: Dokumentvorschau – Vorschaubild über Quick Look (hier ein Ersatzprogramm), Cache, Fehlerfälle."""
import os, stat, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from documents_store import DocumentsStore
from server import document_thumb, document_open_external, document_preview_file, doc_tempname

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp); docs = DocumentsStore(tmp / "module-dokumente.sqlite3")
    rev, _ = docs.tree()
    docs.save({"folders": [], "modules": [{"id": "m1", "name": "Statistik", "folder": "", "color": "lilac", "courses": [], "notes": ""}]}, rev)
    doc = docs.upload({"module_id": "m1", "filename": "VL7: Regression.pdf", "title": "VL 7", "category": "Vorlesungsfolien"}, b"%PDF-1.4\n%Test\n")["documents"][0]
    # Ersatz für /usr/bin/qlmanage: schreibt ein PNG unter dem erwarteten Namen
    tool = tmp / "qlmanage"
    tool.write_text("#!/bin/sh\nwhile [ $# -gt 0 ]; do case \"$1\" in -o) out=$2; shift 2;; -t) shift;; -s) shift 2;; *) f=$1; shift;; esac; done\n"
                    "printf '\\211PNG\\r\\n\\032\\n%0200d' 0 > \"$out/$(basename \"$f\").png\"\n")
    tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
    cache = tmp / ".dokument-vorschau"
    r = document_thumb(docs, cache, doc["id"], 480, str(tool))
    assert r["image"].startswith("data:image/png;base64,"), r
    assert (cache / f"{doc['id']}-480.png").is_file()
    tool.unlink()  # zweiter Aufruf kommt aus dem Cache, ohne Programm
    assert document_thumb(docs, cache, doc["id"], 480, str(tool))["image"] == r["image"]
    assert document_thumb(docs, cache, doc["id"], 1400, str(tool))["image"] == ""  # ohne Quick Look: keine Vorschau, kein Fehler
    try: document_thumb(docs, cache, "unbekannt", 480, str(tool)); raise AssertionError("unbekanntes Dokument angenommen")
    except ValueError: pass
    assert "/" not in doc_tempname("a/b:c.pdf") and doc_tempname("") == "Dokument"
    if sys.platform != "darwin":
        try: document_open_external(docs, doc["id"]); raise AssertionError("außerhalb des Mac geöffnet")
        except ValueError: pass
    pf = Path(document_preview_file(docs, doc["id"])["path"])
    assert pf.parent.name == "Day by Day Dokumente" and pf.read_bytes().startswith(b"%PDF")
    docs.close()
print("PASS Dokumentvorschau: Arbeitskopie für Quick Look, Vorschaubild, Cache, ohne Quick Look, unbekanntes Dokument, sichere Dateinamen")
