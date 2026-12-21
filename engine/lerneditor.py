"""Notizeditor für die eigene Lern-Engine (gleiche Schnittstelle wie editor_bridge.NoteEditor)."""
import base64, csv, html, io, json, math, re, time
from pathlib import Path
from urllib.parse import unquote

import lernrender as R

STOCK_KEYS = [(1, "basic"), (2, "reverse"), (3, "optional"), (4, "typed"), (5, "cloze"), (6, "io")]
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif"}


class Note:
    """Bearbeitbare Notiz (wie anki.notes.Note, nur was der Editor braucht)."""

    def __init__(self, engine, model, fields, tags, nid=None):
        self.engine, self.model, self.fields, self.tags, self.id = engine, model, dict(fields), list(tags), nid

    def keys(self):
        return [f["name"] for f in self.model["flds"]]

    def cloze_numbers(self):
        out = set()
        for v in self.fields.values():
            out |= R.cloze_numbers(v)
        return out


IO_KNOWN = {"left", "top", "width", "height", "rx", "ry", "points", "oi"}
IO_KEEP_RE = re.compile(r"\{\{c\d{1,3}::image-occlusion:[a-z-]{1,20}(?::(?:\\.|[^{}<>\\])*)?\}\}")


class LernNoteEditor:
    def __init__(self, engine, sanitizer):
        self.engine = engine
        self.sanitizer = sanitizer

    def idle(self, adding=False):
        # Neue Notizen dürfen während einer Lernrunde hinzugefügt werden (wie Ankis „Hinzufügen“);
        # bestehende Notizen werden während des Lernens nur über review_save geändert.
        if self.engine.pending and not adding:
            raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")

    def catalog(self, read_only=False):
        e = self.engine
        if not read_only:
            self.idle(adding=True)
            for _, key in STOCK_KEYS:
                e.stock_model(key)
            e.mc_model()
        types = []
        for m in e.store.models.values():
            kind = m.get("originalStockKind", 0)
            fields = [{"name": f["name"], "sticky": bool(f.get("sticky")), "rtl": bool(f.get("rtl"))} for f in m["flds"]]
            names = [f["name"] for f in fields]
            special = "io" if kind == 6 and {"Occlusion", "Image"} <= set(names) else "mc" if m["name"].startswith("Day by Day · Multiple Choice") and names == ["Question", "Options", "Correct", "Explanation"] else "cloze" if m.get("type") == 1 else "standard"
            types.append({"id": str(m["id"]), "name": m["name"], "kind": kind, "special": special, "fields": fields,
                          "templates": [{"name": t["name"], "ord": t["ord"]} for t in m["tmpls"]]})
        decks = [{"id": str(d["id"]), "name": d["name"]} for d in sorted(e.store.decks.values(), key=lambda d: d["name"].casefold()) if not d.get("dyn")]
        default_type = int(e.store.meta.get("last_notetype", 0)) or next((m["id"] for m in e.store.models.values() if m.get("originalStockKind") == 1), next(iter(e.store.models)))
        default_deck = int(e.store.meta.get("last_deck", 0)) or next((d["id"] for d in e.store.decks.values() if d["id"] != 1), 1)
        return {"types": types, "decks": decks, "default_type": str(default_type), "default_deck": str(default_deck)}

    def media_map(self, fields):
        out = {}
        for raw in fields.values():
            for match in re.finditer(r'''(?:src\s*=\s*["']([^"']+)["']|\[sound:([^\]]+)\])''', raw, re.I):
                name = html.unescape(match[1] or match[2])
                url = self.engine.media_url(name)
                if url:
                    out[name] = url
        return out

    def read(self, card_id):
        e = self.engine
        c = e.card(card_id); n = e.note(c["note_id"])
        ords = [r[0] for r in e.store.db.execute("select ord from cards where note_id=?", (n["id"],))]
        return {"card_id": str(c["id"]), "type_id": str(n["mid"]), "deck_id": str(c.get("odid") or c["deck_id"]), "fields": n["fields"], "tags": " ".join(n["tags"]),
                "ordinal": c["ord"], "max_ordinal": max(ords, default=-1), "siblings": len(ords), "media": self.media_map(n["fields"])}

    def upload(self, data):
        self.idle(adding=True)
        name = str(data.get("name", ""))
        if not self.engine.valid_media_name(name) or name.lower().endswith(".svg"):
            raise ValueError("Bitte ein Bild, Audio oder Video in einem unterstützten Format auswählen.")
        if len(data.get("data", "")) > 28 * 1024 * 1024:
            raise ValueError("Maximal 20 MB pro Datei.")
        raw = base64.b64decode(data.get("data", ""), validate=True)
        if not 0 < len(raw) <= 20 * 1024 * 1024:
            raise ValueError("Leere Datei oder größer als 20 MB.")
        stored = self.engine.write_media(name, raw)
        return {"name": stored, "url": self.engine.media_url(stored), "image": Path(stored).suffix.lower() in IMAGE_EXT}

    def clean(self, raw):
        if not isinstance(raw, str) or len(raw) > 1_000_000:
            raise ValueError("Ein Feld ist zu groß oder ungültig.")

        def local(name):
            name = html.unescape(name)
            if self.engine.media_url(name):
                return name if (self.engine.store.media_dir / name).is_file() else unquote(name)
            return ""
        p = self.sanitizer(local); p.feed(raw); p.close()
        return "".join(p.out)

    def image_masks(self, info):
        name = str(info.get("name", ""))
        if not self.engine.media_url(name) or Path(name).suffix.lower() not in IMAGE_EXT:
            raise ValueError("Bitte zuerst ein Bild auswählen.")
        masks = info.get("masks", [])
        if info.get("mode") not in {"one", "all"}:
            raise ValueError("Bitte einen Verdeckungsmodus auswählen.")
        if not isinstance(masks, list) or not 1 <= len(masks) <= 500:
            raise ValueError("Bitte mindestens eine Bildverdeckung zeichnen (max. 500).")

        def num(v):
            v = float(v) / 100
            if not math.isfinite(v) or not 0 <= v <= 1.00001:
                raise ValueError("Ungültige Bildmaske.")
            return v
        out = []
        for mask in masks:
            group = mask.get("group")
            if type(group) is not int or not 1 <= group <= 500:
                raise ValueError("Ungültige Kartengruppe.")
            x, y, w, h = [num(mask[k]) for k in ("x", "y", "w", "h")]
            if w <= 0 or h <= 0 or x + w > 1.0001 or y + h > 1.0001:
                raise ValueError("Ungültige Bildmaske.")
            shape = mask.get("shape")
            if shape == "ellipse":
                spec = f"ellipse:left={x:.6f}:top={y:.6f}:rx={w / 2:.6f}:ry={h / 2:.6f}"
            elif shape == "polygon":
                points = mask.get("points", [])
                if not 3 <= len(points) <= 250:
                    raise ValueError("Ungültiges Polygon.")
                pts = " ".join(f"{x + num(p[0]) * w:.6f},{y + num(p[1]) * h:.6f}" for p in points)
                spec = f"polygon:left={x:.6f}:top={y:.6f}:points={pts}"
            elif shape == "rect":
                spec = f"rect:left={x:.6f}:top={y:.6f}:width={w:.6f}:height={h:.6f}"
            else:
                raise ValueError("Unbekannte Maskenform.")
            # Zusätzliche Anki-Angaben (z. B. Drehung, Farbe) unverändert mitführen
            extra = mask.get("extra") or {}
            if not isinstance(extra, dict) or len(extra) > 12:
                raise ValueError("Ungültige Maskenangaben.")
            for key, value in extra.items():
                if not re.fullmatch(r"[a-zA-Z]{1,20}", str(key)) or key in IO_KNOWN or not isinstance(value, str) or len(value) > 200 or re.search(r"[{}<>\n]", value):
                    raise ValueError("Ungültige Maskenangabe.")
                spec += ":" + key + "=" + value.replace("\\", "\\\\").replace(":", "\\:")
            out.append("{{c" + str(group) + "::image-occlusion:" + spec + (":oi=1" if info.get("mode") == "all" else "") + "}}")
        keep = info.get("keep") or []
        if not isinstance(keep, list) or len(keep) > 500:
            raise ValueError("Ungültige Beschriftungen.")
        for raw in keep:
            if not isinstance(raw, str) or len(raw) > 4000 or not IO_KEEP_RE.fullmatch(raw):
                raise ValueError("Ungültige Beschriftung in der Bildverdeckung.")
            out.append(raw)
        return {"Occlusion": "".join(out), "Image": '<img src="' + html.escape(name, quote=True) + '">'}

    def prepare(self, data):
        self.idle(adding=not data.get("card_id"))
        e = self.engine
        old = None
        if data.get("card_id"):
            c = e.card(int(data["card_id"])); n = e.note(c["note_id"])
            if str(n["mid"]) != str(data["type_id"]):
                raise ValueError("Notiztyp bestehender Karten kann hier nicht gewechselt werden.")
            old = n
            note = Note(e, n["model"], n["fields"], n["tags"], n["id"])
        else:
            model = e.store.models.get(int(data["type_id"]))
            if not model:
                raise ValueError("Notiztyp nicht gefunden.")
            if e.exists(data["deck_id"]).get("dyn"):
                raise ValueError("Bitte einen regulären Stapel auswählen.")
            note = Note(e, model, {f["name"]: "" for f in model["flds"]}, [])
        fields = dict(data.get("fields", {}))
        original = dict(note.fields)
        if set(fields) != set(original):
            raise ValueError("Die Felder passen nicht zum Notiztyp.")
        if data.get("io") is not None:
            if not {"Occlusion", "Image"} <= set(fields):
                raise ValueError("Falscher Notiztyp für Bildverdeckung.")
            fields.update(self.image_masks(data["io"]))
        for key, val in fields.items():
            if not isinstance(val, str):
                raise ValueError("Ungültiges Feld.")
            if not old or val != original[key]:
                note.fields[key] = self.clean(val)
        note.tags = str(data.get("tags", "")).split()
        if note.model["name"].startswith("Day by Day · Multiple Choice"):
            options = [x.strip() for x in re.split(r"<br\s*/?>|\n", note.fields["Options"], flags=re.I)]
            correct = re.split(r"[,;\s]+", note.fields["Correct"].strip())
            if not 2 <= len(options) <= 100 or not all(options) or not all(x.isdigit() and 1 <= int(x) <= len(options) for x in correct):
                raise ValueError("Multiple Choice: mindestens zwei Optionen und gültige Lösungsnummern (z. B. 1, 3) angeben.")
        return note, old is not None

    def _ords(self, note):
        ords = R.card_ordinals(note.model, note.fields)
        if note.model.get("type") == 1 and not ords:
            raise ValueError("Bitte mindestens eine Lücke bzw. Maske erstellen.")
        if not ords:
            raise ValueError("Bitte die erforderlichen Felder für mindestens eine Karte ausfüllen.")
        return ords

    def preview(self, data):
        note, _ = self.prepare(data)
        model = note.model
        ords = self._ords(note)
        cards = []
        for ordinal in ords[:30]:
            if model.get("type") == 1:
                name = ("Bildverdeckung " if model.get("originalStockKind") == 6 else "Lücke ") + str(ordinal + 1)
            else:
                name = next(t["name"] for t in model["tmpls"] if t["ord"] == ordinal)
            q, a = R.render_card(model, note.fields, ordinal, "", " ".join(note.tags))
            cards.append({"ordinal": ordinal, "name": name, "question": self.engine.clean_html(q), "answer": self.engine.clean_html(a, answer=True)})
        return {"cards": cards, "total": len(ords), "fields": dict(note.fields), "media": self.media_map(dict(note.fields))}

    def review_prepare(self, data):
        e = self.engine; pending = e.pending
        if not pending or data.get("review_token") != pending[0] or str(data.get("card_id")) != str(pending[1]["id"]):
            raise ValueError("Die aktuelle Karte hat sich geändert.")
        n = e.note(pending[1]["note_id"])
        io_data = data.get("io")
        if io_data is not None and (not str(io_data.get("name", "")) or str(io_data.get("name", "")) not in html.unescape(n["fields"].get("Image", ""))):
            raise ValueError("Ein neues Bild bitte nach dem Pausieren einfügen; die Masken kannst du hier ändern.")
        if io_data is None and any(k in n["fields"] and data.get("fields", {}).get(k) != n["fields"][k] for k in ("Occlusion", "Image")):
            raise ValueError("Bild und Maskengeometrie bitte im Maskeneditor bearbeiten.")
        original = {**data, "io": None, "fields": dict(n["fields"]), "tags": " ".join(n["tags"])}
        e.pending = None
        try:
            before = self.preview(original)
            after = self.preview(data)
            if io_data is None and (before["total"] != after["total"] or [c["ordinal"] for c in before["cards"]] != [c["ordinal"] for c in after["cards"]]):
                raise ValueError("Änderungen an der Kartenstruktur bitte außerhalb der Lernsitzung vornehmen.")
            return after
        finally:
            e.pending = pending

    def review_preview(self, data):
        return self.review_prepare(data)

    def review_save(self, data):
        self.review_prepare(data)
        e = self.engine; pending = e.pending
        e.pending = None
        try:
            result = self.save(data)
        except Exception:
            e.pending = pending
            raise
        if not result.get("saved"):
            e.pending = pending
            return result
        # Gelöschte Karten (z. B. entfernte Maskengruppe) nicht über „Vorherige Karte“ wiederbeleben
        alive = lambda cid: e.store.db.execute("select 1 from cards where id=?", (cid,)).fetchone() is not None
        e.answered = [x for x in e.answered if alive(x[0])]
        try:
            prefer = pending[1]["id"] if alive(pending[1]["id"]) else None
            result["review"] = e.next(prefer=prefer)
        except Exception as exc:
            result["review"] = {"status": "card_error", "deck": e.deck["name"], "deck_id": str(e.deck["id"]), "answers": e.answers, "counts": {},
                                "message": "Notiz gespeichert. Bitte erneut prüfen: " + str(exc)}
        return result

    def fields_check(self, note):
        first = note.fields[note.model["flds"][0]["name"]]
        if not R.strip_html(first).strip() and not re.search(r"<img|\[sound:", first, re.I):
            return 1
        if note.model.get("type") == 1 and not note.cloze_numbers():
            return 3
        key = R.strip_html(first).strip()
        for nid, flds in self.engine.store.db.execute("select id, fields from notes where notetype_id=?", (note.model["id"],)):
            if nid != note.id and R.strip_html(json.loads(flds)[0]).strip() == key:
                return 2
        return 0

    def save(self, data):
        e = self.engine
        note, editing = self.prepare(data)
        code = self.fields_check(note)
        if code == 1:
            raise ValueError("Das erste Feld der Notiz darf nicht leer sein.")
        if code == 3:
            raise ValueError("Bitte eine gültige Lücke im Lückentext-Feld erstellen.")
        if code == 2 and not data.get("allow_duplicate"):
            return {"saved": False, "warning": "Eine Notiz mit demselben ersten Feld existiert bereits. Trotzdem speichern?"}
        self._ords(note)
        db = e.store.db
        before = {r[0] for r in db.execute("select id from cards where note_id=?", (note.id,))} if editing else set()
        removed = []
        if editing and data.get("io") is not None:
            valid = {n - 1 for n in note.cloze_numbers() if n > 0}
            if not valid:
                raise ValueError("Bitte mindestens eine Bildverdeckung behalten.")
            removed = [r[0] for r in db.execute("select id from cards where note_id=? and ord not in (%s)" % ",".join(map(str, valid)), (note.id,))]
            if removed and not data.get("allow_empty_removal"):
                return {"saved": False, "requires_empty_confirmation": True,
                        "warning": f"Durch die geänderten Gruppen oder gelöschten Masken werden {len(removed)} bisherige Karte(n) leer. Diese Karten samt ihrem Lernverlauf löschen? Alle verbleibenden Karten behalten ihren Lernstand. Abbrechen lässt die ganze Notiz unverändert."}
        db.execute("begin")
        try:
            if editing:
                e._write_note_fields(note.id, note.model, note.fields, note.tags)
                e._generate_missing_cards(note.id)
                if removed:
                    db.execute("delete from cards where id in (%s)" % ",".join(map(str, removed)))
                nid = note.id
            else:
                nid = e.add_note_raw(note.model, note.fields, note.tags, int(data["deck_id"]))
                e.store.set_meta("last_notetype", note.model["id"]); e.store.set_meta("last_deck", int(data["deck_id"]))
            db.execute("commit")
        except Exception:
            db.execute("rollback"); raise
        after = {r[0] for r in db.execute("select id from cards where note_id=?", (nid,))}
        return {"saved": True, "note_id": str(nid), "cards": len(after), "created": len(after - before),
                "message": ("Notiz aktualisiert." if editing else f"Notiz gespeichert · {len(after)} Karte(n) erstellt."), **e.deck_list()}


def add_simple_note(e, data):
    """Älterer einfacher Kartendialog (Frage/Antwort, Lückentext, MC, Bildverdeckung)."""
    if e.pending:
        raise ValueError("Bitte die Sitzung zuerst pausieren.")
    did = int(data["deck_id"]); e.exists(did)
    kind = data.get("type", "basic")

    def attachments(which):
        out = []
        for item in data.get(which, []):
            name = Path(str(item["name"])).name
            raw = base64.b64decode(item["data"], validate=True)
            if len(raw) > 20 * 1024 * 1024 or not e.valid_media_name(name):
                raise ValueError("Datei zu groß oder nicht unterstützter Medientyp.")
            fname = e.write_media(name, raw)
            out.append('<img src="' + html.escape(fname, quote=True) + '">' if Path(fname).suffix.lower() in IMAGE_EXT | {".svg"} else "[sound:" + fname + "]")
        return "<br>".join(out)
    q = html.escape(str(data.get("question", "")).strip()).replace("\n", "<br>"); a = html.escape(str(data.get("answer", "")).strip()).replace("\n", "<br>")
    front = attachments("front_media"); back = attachments("back_media")
    if kind == "occlusion":
        item = data.get("image") or {}; name = Path(str(item.get("name", ""))).name
        raw = base64.b64decode(item.get("data", ""), validate=True)
        if not raw or len(raw) > 20 * 1024 * 1024 or Path(name).suffix.lower() not in IMAGE_EXT:
            raise ValueError("Bitte ein unterstütztes Bild bis 20 MB auswählen.")
        fname = e.write_media(name, raw)
        masks = [dict(m, group=i) for i, m in enumerate(data.get("masks", []), 1)]
        ed = LernNoteEditor(e, None)
        io = ed.image_masks({"name": fname, "mode": "all" if data.get("mask_mode") == "all" else "one", "masks": masks})
        model = e.stock_model("io")
        fields = {"Occlusion": io["Occlusion"], "Image": io["Image"], "Header": q, "Back Extra": a, "Comments": ""}
    elif kind == "mc":
        options = [str(x).strip() for x in data.get("choices", [])]; correct = sorted(set(int(x) for x in data.get("correct", [])))
        if not q or len(options) < 2 or any(not x for x in options) or not correct or any(i < 0 or i >= len(options) for i in correct):
            raise ValueError("Optionen und korrekte Antworten fehlen.")
        model = e.mc_model()
        fields = {"Question": q + ("<br>" + front if front else ""), "Options": "<br>".join(html.escape(x) for x in options),
                  "Correct": ", ".join(str(i + 1) for i in correct), "Explanation": a + ("<br>" + back if back else "")}
    else:
        keys = {"basic": "basic", "reverse": "reverse", "typed": "typed", "cloze": "cloze"}
        if kind not in keys:
            raise ValueError("Unbekannter Kartentyp.")
        model = e.stock_model(keys[kind])
        if kind == "cloze":
            if not re.search(r"\{\{c[1-9]\d*::", q):
                raise ValueError("Bitte mindestens eine {{c1::Lücke}} eingeben.")
            fields = {"Text": q + ("<br>" + front if front else ""), "Back Extra": a + ("<br>" + back if back else "")}
        else:
            if not (q or front) or not (a or back):
                raise ValueError("Vorderseite und Rückseite fehlen.")
            fields = {"Front": q + ("<br>" + front if front else ""), "Back": a + ("<br>" + back if back else "")}
    e.store.db.execute("begin")
    e.add_note_raw(model, fields, [], did)
    e.store.db.execute("commit")
    return {**e.deck_list(), "message": "Karte(n) gespeichert."}


def import_text(e, data):
    if e.pending:
        raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")
    did = int(data["deck_id"]); e.exists(did)
    raw = base64.b64decode(data["data"], validate=True)
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError("Textimport: maximal 10 MB.")
    text = raw.decode("utf-8-sig"); suffix = Path(str(data["name"])).suffix.lower()
    rows = []; header = {}
    if suffix == ".json":
        parsed = json.loads(text)
        if not isinstance(parsed, list):
            raise ValueError("JSON muss eine Liste von Frage-Antwort-Karten sein. Vorschau-Sicherungen sind keine echten Anki-Pakete.")
        for c in parsed:
            if isinstance(c, dict):
                rows.append([str(c.get("question", c.get("q", c.get("front", "")))), str(c.get("answer", c.get("a", c.get("back", "")))), str(c.get("tags", ""))])
    else:
        if suffix not in {".tsv", ".txt", ".csv"}:
            raise ValueError("Bitte TSV, TXT, CSV oder JSON wählen.")
        while text.startswith("#") and "\n" in text:
            line, rest = text.split("\n", 1)
            if ":" not in line:
                break
            key, value = line[1:].split(":", 1); header[key.strip().lower()] = value.strip().lower(); text = rest
        if any(k in header for k in ("deck column", "notetype column", "guid column", "tags column")):
            raise ValueError("Textdatei enthält spezielle Spaltenzuordnungen. Bitte als einfaches Frage-Antwort-TSV (optional Tags) exportieren oder APKG benutzen.")
        delim = {"tab": "\t", "comma": ",", "semicolon": ";", "pipe": "|", "colon": ":"}.get(header.get("separator", ""))
        if not delim:
            if suffix == ".tsv":
                delim = "\t"
            else:
                try:
                    delim = csv.Sniffer().sniff(text[:4096], delimiters="\t,;|").delimiter
                except csv.Error:
                    delim = "\t" if "\t" in text else ","
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        if rows and len(rows[0]) >= 2 and rows[0][0].strip().lower() in {"frage", "question", "front", "vorderseite"} and rows[0][1].strip().lower() in {"antwort", "answer", "back", "rückseite"}:
            rows.pop(0)
    if any(len(r) > 3 for r in rows):
        raise ValueError("Mehr als drei Spalten: Bitte Frage, Antwort und optional Tags wählen oder das vollständige APKG importieren.")
    valid = [(r[0], r[1], r[2] if len(r) > 2 else "") for r in rows if len(r) >= 2 and r[0].strip() and r[1].strip()]
    if not valid:
        raise ValueError("Keine gültigen Frage-Antwort-Paare gefunden.")
    if len(valid) > 100000:
        raise ValueError("Bitte in kleineren Dateien importieren.")
    e.backup()
    model = e.stock_model("basic")
    is_html = header.get("html") == "true"
    existing = {}
    for nid, flds in e.store.db.execute("select n.id, n.fields from notes n join cards c on c.note_id=n.id where n.notetype_id=? and c.deck_id=?", (model["id"], did)):
        existing[R.strip_html(json.loads(flds)[0]).strip()] = nid
    new = dup = 0
    e.store.db.execute("begin")
    try:
        for q, a, tags in valid:
            f = q if is_html else html.escape(q); b = a if is_html else html.escape(a)
            if R.strip_html(f).strip() in existing:
                dup += 1; continue
            nid = e.add_note_raw(model, {"Front": f, "Back": b}, tags.split(), did)
            existing[R.strip_html(f).strip()] = nid; new += 1
        e.store.db.execute("commit")
    except Exception:
        e.store.db.execute("rollback"); raise
    return {**e.deck_list(), "message": f"Textimport: {new} neue, {dup} bereits vorhandene Notizen. {len(rows) - len(valid)} unvollständige Zeilen übersprungen. Textdateien enthalten keinen früheren Lernstand."}
