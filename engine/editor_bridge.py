"""Rich note authoring against the original Anki collection."""
from __future__ import annotations
import base64, html, math, re
from pathlib import Path
from urllib.parse import unquote
from anki import notetypes_pb2

class NoteEditor:
    def __init__(self, engine, sanitizer):
        self.engine=engine
        self.col=engine.col
        self.sanitizer=sanitizer

    def idle(self):
        if self.engine.pending: raise ValueError("Bitte die laufende Lernsitzung zuerst pausieren.")

    def catalog(self,read_only=False):
        if not read_only:self.idle()
        # Keep imported note types intact. Provide the original stock templates
        # even if an imported collection has renamed or removed them.
        stock=[
            (1,"Basic",["Front","Back"]),
            (2,"Basic (and reversed card)",["Front","Back"]),
            (3,"Basic (optional reversed card)",["Front","Back","Add Reverse"]),
            (4,"Basic (type in the answer)",["Front","Back"]),
            (5,"Cloze",["Text","Back Extra"]),
            (6,"Image Occlusion",["Occlusion","Image","Header","Back Extra","Comments"]),
        ]
        for kind,name,fields in ([] if read_only else stock):
            if not any(m.get("originalStockKind")==kind and [f["name"] for f in m["flds"]]==fields for m in self.col.models.all()):
                self.engine.stock_model(kind,name,fields)
        if not read_only:self.engine.mc_model()
        types=[]
        for m in self.col.models.all():
            kind=m.get("originalStockKind",0)
            fields=[{"name":f["name"],"sticky":bool(f.get("sticky")), "rtl":bool(f.get("rtl"))} for f in m["flds"]]
            names=[f["name"] for f in fields]
            special="io" if kind==6 and {"Occlusion","Image"}<=set(names) else "mc" if m["name"].startswith("Day by Day · Multiple Choice") and names==["Question","Options","Correct","Explanation"] else "cloze" if m["type"]==1 else "standard"
            types.append({"id":str(m["id"]),"name":m["name"],"kind":kind,"special":special,"fields":fields,"templates":[{"name":t["name"],"ord":t["ord"]} for t in m["tmpls"]]})
        decks=[{"id":str(d.id),"name":d.name} for d in self.col.decks.all_names_and_ids(skip_empty_default=False) if not self.engine.exists(d.id).get("dyn")]
        return {"types":types,"decks":decks,"default_type":str(self.col.models.current()["id"]),"default_deck":str(self.col.decks.current()["id"])}

    def media_map(self, fields):
        out={}
        for raw in fields.values():
            for match in re.finditer(r'''(?:src\s*=\s*["']([^"']+)["']|\[sound:([^\]]+)\])''',raw,re.I):
                name=html.unescape(match[1] or match[2])
                url=self.engine.media_url(name)
                if url: out[name]=url
        return out

    def read(self, card_id):
        c=self.col.get_card(int(card_id)); n=c.note()
        fields=dict(n.items())
        return {"card_id":str(c.id),"type_id":str(n.mid),"deck_id":str(c.odid or c.did),"fields":fields,"tags":" ".join(n.tags),"ordinal":c.ord,"max_ordinal":max((card.ord for card in n.cards()),default=-1),"siblings":len(n.card_ids()),"media":self.media_map(fields)}

    def upload(self, data):
        self.idle()
        name=str(data.get("name",""))
        if not self.engine.valid_media_name(name) or name.lower().endswith(".svg"):
            raise ValueError("Bitte ein Bild, Audio oder Video in einem unterstützten Format auswählen.")
        if len(data.get("data",""))>28*1024*1024: raise ValueError("Maximal 20 MB pro Datei.")
        raw=base64.b64decode(data.get("data",""),validate=True)
        if not 0<len(raw)<=20*1024*1024: raise ValueError("Leere Datei oder größer als 20 MB.")
        stored=self.col.media.write_data(name,raw)
        return {"name":stored,"url":self.engine.media_url(stored),"image":Path(stored).suffix.lower() in {".png",".jpg",".jpeg",".gif",".webp",".bmp",".avif"}}

    def clean(self, raw):
        if not isinstance(raw,str) or len(raw)>1_000_000: raise ValueError("Ein Feld ist zu groß oder ungültig.")
        # Keep only safe rich text and actual collection media names. Preserve
        # unchanged original imported fields separately in prepare().
        def local(name):
            name=html.unescape(name)
            if self.engine.media_url(name):
                return name if (Path(self.col.media.dir())/name).is_file() else unquote(name)
            return ""
        p=self.sanitizer(local);p.feed(raw);p.close()
        return "".join(p.out)

    def image_masks(self, info):
        name=str(info.get("name",""))
        if not self.engine.media_url(name) or Path(name).suffix.lower() not in {".png",".jpg",".jpeg",".webp",".gif",".bmp",".avif"}:
            raise ValueError("Bitte zuerst ein Bild auswählen.")
        masks=info.get("masks",[])
        if info.get("mode") not in {"one","all"}: raise ValueError("Bitte einen Verdeckungsmodus auswählen.")
        if not isinstance(masks,list) or not 1<=len(masks)<=500: raise ValueError("Bitte mindestens eine Bildverdeckung zeichnen (max. 500).")
        def num(v):
            v=float(v)/100
            if not math.isfinite(v) or not 0<=v<=1.00001: raise ValueError("Ungültige Bildmaske.")
            return v
        out=[]
        for mask in masks:
            group=mask.get("group")
            if type(group) is not int or not 1<=group<=500: raise ValueError("Ungültige Kartengruppe.")
            x,y,w,h=[num(mask[k]) for k in ("x","y","w","h")]
            if w<=0 or h<=0 or x+w>1.0001 or y+h>1.0001: raise ValueError("Ungültige Bildmaske.")
            shape=mask.get("shape")
            if shape=="ellipse": spec=f"ellipse:left={x:.6f}:top={y:.6f}:rx={w/2:.6f}:ry={h/2:.6f}"
            elif shape=="polygon":
                points=mask.get("points",[])
                if not 3<=len(points)<=250: raise ValueError("Ungültiges Polygon.")
                pts=" ".join(f"{x+num(p[0])*w:.6f},{y+num(p[1])*h:.6f}" for p in points)
                spec=f"polygon:left={x:.6f}:top={y:.6f}:points={pts}"
            elif shape=="rect": spec=f"rect:left={x:.6f}:top={y:.6f}:width={w:.6f}:height={h:.6f}"
            else: raise ValueError("Unbekannte Maskenform.")
            out.append("{{c"+str(group)+"::image-occlusion:"+spec+(":oi=1" if info.get("mode")=="all" else "")+"}}")
        return {"Occlusion":"".join(out),"Image":'<img src="'+html.escape(name,quote=True)+'">'}

    def prepare(self,data):
        self.idle()
        old=None
        if data.get("card_id"):
            old=self.col.get_card(int(data["card_id"])).note()
            if str(old.mid)!=str(data["type_id"]): raise ValueError("Notiztyp bestehender Karten kann hier nicht gewechselt werden.")
            note=old
        else:
            model=self.col.models.get(int(data["type_id"]))
            if not model: raise ValueError("Notiztyp nicht gefunden.")
            deck=self.engine.exists(data["deck_id"])
            if deck.get("dyn"): raise ValueError("Bitte einen regulären Stapel auswählen.")
            note=self.col.new_note(model)
        fields=dict(data.get("fields",{}))
        original=dict(note.items())
        if set(fields)!=set(original): raise ValueError("Die Felder passen nicht zum Notiztyp.")
        if data.get("io") is not None:
            if not {"Occlusion","Image"}<=set(fields): raise ValueError("Falscher Notiztyp für Bildverdeckung.")
            fields.update(self.image_masks(data["io"]))
        for key,val in fields.items():
            if not isinstance(val,str): raise ValueError("Ungültiges Feld.")
            if not old or val!=original[key]: note[key]=self.clean(val)
        note.tags=str(data.get("tags","")).split()
        if note.note_type()["name"].startswith("Day by Day · Multiple Choice"):
            options=[x.strip() for x in re.split(r"<br\s*/?>|\n",note["Options"],flags=re.I)]
            correct=re.split(r"[,;\s]+",note["Correct"].strip())
            if not 2<=len(options)<=100 or not all(options) or not all(x.isdigit() and 1<=int(x)<=len(options) for x in correct):
                raise ValueError("Multiple Choice: mindestens zwei Optionen und gültige Lösungsnummern (z. B. 1, 3) angeben.")
        return note, old is not None

    def preview(self,data):
        note,_=self.prepare(data)
        model=note.note_type()
        if model["type"]==1:
            ords=sorted(n-1 for n in note.cloze_numbers_in_fields() if n>0)
            if not ords: raise ValueError("Bitte mindestens eine Lücke bzw. Maske erstellen.")
        else:
            ords=[t["ord"] for t in model["tmpls"]]
            # Anki stores the field requirements for each standard template.
            def filled(index):
                val=note.fields[index]
                return bool(re.sub(r"<(?:/?(?:div|p|span|b|i|u)|br)[^>]*>|&nbsp;|\s", "", val, flags=re.I))
            for ordinal, mode, indices in model.get("req",[]):
                if mode in ("all","any") and not (all if mode=="all" else any)(filled(i) for i in indices) and ordinal in ords:
                    ords.remove(ordinal)
            if not ords: raise ValueError("Bitte die erforderlichen Felder für mindestens eine Karte ausfüllen.")
        cards=[]
        for ordinal in ords[:30]:
            c=note.ephemeral_card(ord=ordinal)
            if model["type"]==1: name=("Bildverdeckung " if model.get("originalStockKind")==6 else "Lücke ")+str(ordinal+1)
            else: name=next(t["name"] for t in model["tmpls"] if t["ord"]==ordinal)
            cards.append({"ordinal":ordinal,"name":name,"question":self.engine.clean_html(c.question(),c),"answer":self.engine.clean_html(c.answer(),c,True)})
        return {"cards":cards,"total":len(ords),"fields":dict(note.items()),"media":self.media_map(dict(note.items()))}

    def review_prepare(self,data):
        pending=self.engine.pending
        if not pending or data.get("review_token")!=pending[0] or str(data.get("card_id"))!=str(pending[1].id):
            raise ValueError("Die aktuelle Karte hat sich geändert.")
        note=pending[1].note()
        if data.get("io") is not None or any(k in note and data.get("fields",{}).get(k)!=note[k] for k in ("Occlusion","Image")):
            raise ValueError("Bild und Maskengeometrie bitte nach dem Pausieren bearbeiten.")
        original={**data,"fields":dict(note.items()),"tags":" ".join(note.tags)}
        # The normal editor validates the candidate without writing. Compare
        # generated ordinals so a correction cannot create or remove siblings.
        self.engine.pending=None
        try:
            before=self.preview(original)
            after=self.preview(data)
            if before["total"]!=after["total"] or [c["ordinal"] for c in before["cards"]]!=[c["ordinal"] for c in after["cards"]]:
                raise ValueError("Änderungen an der Kartenstruktur bitte außerhalb der Lernsitzung vornehmen.")
            return after
        finally:self.engine.pending=pending

    def review_preview(self,data):
        return self.review_prepare(data)

    def review_save(self,data):
        self.review_prepare(data)
        pending=self.engine.pending
        self.engine.pending=None
        try:
            result=self.save(data)
        except Exception:
            self.engine.pending=pending
            raise
        if not result.get("saved"):
            self.engine.pending=pending
            return result
        # The scheduler gets a fresh card and token after editing; no rating
        # was recorded and the session's answer counter is not incremented.
        try:
            result["review"]=self.engine.next()
        except Exception as exc:
            result["review"]={"status":"card_error","deck":self.engine.deck["name"],"deck_id":str(self.engine.deck["id"]),"answers":self.engine.answers,"counts":{},"message":"Notiz gespeichert. Bitte erneut prüfen: "+str(exc)}
        return result

    def save(self,data):
        note,editing=self.prepare(data)
        code=int(note.fields_check())
        if code==1: raise ValueError("Das erste Feld der Anki-Notiz darf nicht leer sein.")
        if code in (3,4,5): raise ValueError("Bitte eine gültige Lücke im Lückentext-Feld erstellen.")
        if code==2 and not data.get("allow_duplicate"):
            return {"saved":False,"warning":"Eine Notiz mit demselben ersten Feld existiert bereits. Trotzdem speichern?"}
        before=set(note.card_ids()) if editing else set()
        # Changing a native IO group can leave empty Anki cards behind. Never
        # silently delete a card with history; ask before removing only ordinals
        # made empty by this explicit graphical edit. Retained ordinals keep IDs.
        removed=[]
        if editing and data.get("io") is not None:
            valid={n-1 for n in note.cloze_numbers_in_fields() if n>0}
            if not valid: raise ValueError("Bitte mindestens eine Bildverdeckung behalten.")
            removed=[c.id for c in note.cards() if c.ord not in valid]
            if removed and not data.get("allow_empty_removal"):
                return {"saved":False,"requires_empty_confirmation":True,"warning":f"Durch die geänderten Gruppen oder gelöschten Masken werden {len(removed)} bisherige Karte(n) leer. Diese Karten samt ihrem Lernverlauf löschen? Alle verbleibenden Karten behalten ihren Lernstand. Abbrechen lässt die ganze Notiz unverändert."}
        if editing:
            self.col.update_note(note)
            if removed:
                existing=set(note.card_ids())
                empty=[cid for cid in removed if cid in existing]
                if empty: self.col.remove_cards_and_orphaned_notes(empty)
        else:
            self.col.add_note(note,int(data["deck_id"]))
        after=set(note.card_ids())
        count=len(after-before)
        return {"saved":True,"note_id":str(note.id),"cards":len(after),"created":count,"message":("Notiz aktualisiert." if editing else f"Notiz gespeichert · {len(after)} Karte(n) erstellt."),**self.engine.deck_list()}
