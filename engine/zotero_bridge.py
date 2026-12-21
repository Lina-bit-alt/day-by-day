"""Read-only local Zotero integration. Citation style and sorting are Zotero's own."""
from html.parser import HTMLParser
import json
import re
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request
from urllib.error import URLError, HTTPError
from urllib.parse import urlencode

BASE = "http://127.0.0.1:23119/api/users/0"
MAX_BYTES = 8 * 1024 * 1024
KEY = re.compile(r"^[A-Z0-9]{8}$")
TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")
NONREFERENCES = {"attachment", "note", "annotation"}
MAX_ITEMS = 1000
# Zitierstile (IDs aus dem Zotero Style Repository). Eigene Stil-IDs sind ebenfalls erlaubt,
# wenn der Stil in Zotero installiert ist.
STYLES = {
    "apa": "APA 7",
    "deutsche-gesellschaft-fur-psychologie": "DGPs (Psychologie)",
    "harvard-cite-them-right": "Harvard",
    "chicago-author-date": "Chicago (Autor-Jahr)",
    "modern-language-association": "MLA",
    "din-1505-2": "DIN 1505-2",
    "ieee": "IEEE",
    "vancouver": "Vancouver",
}
STYLE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,90}$")

def style_label(style):
    return STYLES.get(style, style)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def request_zotero(path, params, timeout=15):
    # Fixed local origin, no redirects and no system proxy (never send metadata remotely).
    url = BASE + path + "?" + urlencode(params)
    req = Request(url, headers={"Zotero-API-Version": "3", "Accept": "*/*"}, method="GET")
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as response:
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Die Zotero-Antwort ist zu groß. Bitte eine kleinere Sammlung wählen.")
            return data.decode("utf-8")
    except HTTPError as exc:
        if exc.code == 403:
            raise ValueError("Zotero geöffnet? Erlaube in Zotero unter Einstellungen → Erweitert den Zugriff durch andere Apps auf diesem Computer.") from None
        if exc.code == 404:
            raise ValueError("Die Zotero-Sammlung ist nicht mehr verfügbar. Wähle eine andere Sammlung.") from None
        raise ValueError(f"Zotero meldet HTTP {exc.code}. Bitte Zotero aktualisieren und die Sammlung prüfen.") from None
    except (URLError, TimeoutError, OSError):
        raise ValueError("Zotero ist lokal nicht erreichbar. Starte Zotero und aktiviere den Zugriff in Einstellungen → Erweitert.") from None
    except UnicodeError:
        raise ValueError("Zotero hat eine nicht lesbare Antwort geliefert.") from None

def read_json(path, params, fetch):
    try:
        return json.loads(fetch(path, params))
    except json.JSONDecodeError:
        raise ValueError("Zotero hat keine lesbaren Sammlungs- oder Literaturdaten geliefert.") from None

def list_pages(path, fetch):
    result, seen = [], set()
    for start in range(0, MAX_ITEMS + 100, 100):
        batch = read_json(path, {"format": "json", "limit": 100, "start": start}, fetch)
        if not isinstance(batch, list) or not all(isinstance(x, dict) for x in batch):
            raise ValueError("Ungültige Zotero-Liste.")
        for row in batch:
            k = row.get("key") or (row.get("data") or {}).get("key")
            if not isinstance(k, str) or not KEY.fullmatch(k) or k in seen:
                raise ValueError("Zotero-Liste konnte nicht vollständig eingelesen werden.")
            seen.add(k)
            result.append(row)
        if len(result) > MAX_ITEMS:
            raise ValueError("Mehr als 1.000 Zotero-Einträge. Bitte eine kleinere Sammlung wählen.")
        if len(batch) < 100:
            return result
    raise ValueError("Die Zotero-Liste konnte nicht vollständig eingelesen werden.")

def collections(fetch=request_zotero):
    rows = list_pages("/collections", fetch)
    by_key = {}
    for row in rows:
        d = row.get("data") or {}
        key, name = d.get("key") or row.get("key"), d.get("name")
        if isinstance(key, str) and KEY.fullmatch(key) and isinstance(name, str) and name.strip():
            by_key[key] = {"key": key, "name": name, "parent": d.get("parentCollection")}
    def path(key, seen=None):
        seen = set() if seen is None else seen
        row = by_key[key]
        parent = row["parent"]
        if not isinstance(parent, str) or parent not in by_key or parent in seen or parent == key:
            return row["name"]
        return path(parent, seen | {key}) + " / " + row["name"]
    return {"collections": sorted([{"key": k, "name": path(k)} for k in by_key], key=lambda x: x["name"].casefold())}

class BibliographyParser(HTMLParser):
    """Output formatted *text runs*, not remote HTML. This keeps styling but strips markup,
    external links/images/scripts, event handlers and all untrusted CSS."""
    void = {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
    blocked = {"script", "style", "iframe", "object", "embed", "svg", "math", "template", "noscript"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.entries = []
        self.entry = None
    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        prior = self.stack[-1][1] if self.stack else (False, False, "")
        italic, bold, vertical = prior
        skip = (self.stack[-1][2] if self.stack else False) or tag in self.blocked
        is_entry = tag == "div" and "csl-entry" in (d.get("class") or "").split() and not skip
        if is_entry:
            if self.entry is not None: raise ValueError("Verschachtelte Zotero-Literaturangaben.")
            self.entry = []
        if tag in {"i", "em"}: italic = True
        if tag in {"b", "strong"}: bold = True
        if tag in {"sup","sub"}: vertical = tag
        for decl in (d.get("style") or "").split(";"):
            k, _, v = decl.partition(":"); k, v = k.strip().lower(), v.strip().lower()
            if k == "font-style" and v in {"italic","oblique","normal"}: italic = v != "normal"
            if k == "font-weight" and v in {"bold","normal","400","600","700","800"}: bold = v in {"bold","600","700","800"}
            if k == "vertical-align" and v in {"sup","super","sub","baseline"}: vertical = "sup" if v in {"sup","super"} else "sub" if v=="sub" else ""
        if tag == "br" and not skip: self.handle_data(" ")
        if tag not in self.void: self.stack.append((tag,(italic,bold,vertical),skip,is_entry))
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void: self.handle_endtag(tag)
    def handle_endtag(self, tag):
        if tag in self.void: return
        i = len(self.stack)-1
        while i >= 0 and self.stack[i][0] != tag: i -= 1
        if i < 0: return
        popped = self.stack[i:]; self.stack = self.stack[:i]
        if any(x[3] for x in popped):
            if self.entry and "".join(x["text"] for x in self.entry).strip(): self.entries.append(self.entry)
            self.entry = None
    def handle_data(self, data):
        if self.entry is None or not data or (self.stack and self.stack[-1][2]): return
        italic, bold, vertical = self.stack[-1][1] if self.stack else (False, False, "")
        run = {"text": data, "italic": italic, "bold": bold, "vertical": vertical}
        if self.entry and all(self.entry[-1][k]==run[k] for k in ("italic","bold","vertical")):
            self.entry[-1]["text"] += data
        else: self.entry.append(run)

def parse_bibliography(markup):
    parser = BibliographyParser()
    parser.feed(markup)
    parser.close()
    if parser.entry is not None: raise ValueError("Zotero lieferte eine unvollständige Bibliografie.")
    return parser.entries

def bibliography(key, style="apa", fetch=request_zotero):
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValueError("Bitte eine gültige Zotero-Sammlung auswählen.")
    style = style or "apa"
    if not isinstance(style, str) or not STYLE_ID.fullmatch(style):
        raise ValueError("Bitte einen gültigen Zitierstil wählen.")
    meta = read_json("/collections/" + key, {"format": "json"}, fetch)
    if not isinstance(meta,dict): raise ValueError("Ungültige Zotero-Sammlung.")
    name = (meta.get("data") or {}).get("name")
    if not isinstance(name,str) or not name.strip(): raise ValueError("Die Zotero-Sammlung wurde nicht gefunden.")
    path = "/collections/" + key + "/items/top"
    rows = list_pages(path, fetch)
    types = set()
    count = 0
    for row in rows:
        typ = (row.get("data") or {}).get("itemType")
        if not isinstance(typ,str) or not TYPE.fullmatch(typ):
            raise ValueError("Zotero hat einen unbekannten Quellentyp geliefert.")
        if typ not in NONREFERENCES:
            types.add(typ); count += 1
    if not count:
        return {"collection": key, "name": name, "entries": [], "style": style, "label": style_label(style), "locale": "de-DE"}
    try:
        # Whole collection in one CSL request: Zotero sorts and disambiguates references together.
        markup = fetch(path, {"format": "bib", "style": style, "locale": "de-DE",
                              "linkwrap": "0", "itemType": " || ".join(sorted(types))})
        entries = parse_bibliography(markup)
    except ValueError as exc:
        if count > 150:
            raise ValueError("Zotero konnte die Liste im Stil „%s“ mit mehr als 150 Quellen nicht erzeugen. Bitte eine kleinere Sammlung wählen; die bisherige Liste bleibt erhalten." % style_label(style)) from exc
        if style != "apa" and "HTTP" in str(exc):
            raise ValueError("Zotero konnte den Zitierstil „%s“ nicht verwenden. Installiere ihn in Zotero unter Einstellungen → Zitieren → „+“ bzw. „Weitere Stile …“ und aktualisiere dann erneut." % style_label(style)) from exc
        raise
    if len(entries) != count:
        raise ValueError(f"Zotero lieferte {len(entries)} von {count} erwarteten Quellen. Die bisherige Liste bleibt erhalten; bitte erneut synchronisieren"+(" oder eine kleinere Sammlung wählen." if count>150 else "."))
    return {"collection": key, "name": name, "entries": entries, "style": style, "label": style_label(style), "locale": "de-DE"}
