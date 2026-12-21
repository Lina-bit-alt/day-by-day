"""Kartendarstellung wie Anki: Vorlagen, Lückentext, Eintippen, Bildverdeckung.

Nachgebaut nach rslib/src/template.rs, cloze.rs und image_occlusion; das
Ergebnis wird mit Ankis eigener Ausgabe verglichen (tests/compare_render.py).
"""
import html, re

EMPTY_FIELD = re.compile(r"^(?:\s|</?(?:br|div)\s*/?>)*$", re.I)
CLOZE_OPEN = re.compile(r"\{\{c(\d+(?:,\d+)*)::")
TAG = re.compile(r"\{\{(.*?)\}\}", re.S)


def field_is_empty(text):
    return bool(EMPTY_FIELD.match(text or ""))


def strip_html(text):
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    text = re.sub(r"<(style|script)[^>]*>.*?</\1>", "", text, flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|<div>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]*>", "", text)
    return html.unescape(text).strip()


# ------------------------------------------------------------------ Vorlagen
def parse_template(src):
    """Zerlegt eine Vorlage in einen Baum aus Text, Feldern und Abschnitten."""
    root, stack, pos = [], [], 0
    cur = root
    for m in TAG.finditer(src):
        if m.start() > pos:
            cur.append(("text", src[pos:m.start()]))
        pos = m.end()
        inner = m.group(1).strip()
        if inner.startswith("!"):
            continue
        if inner[:1] in "#^":
            node = ("section", inner[1:].strip(), inner[0] == "^", [])
            cur.append(node)
            stack.append(cur)
            cur = node[3]
        elif inner.startswith("/"):
            if stack:
                cur = stack.pop()
        else:
            cur.append(("field", inner))
    if pos < len(src):
        cur.append(("text", src[pos:]))
    return root


class RenderContext:
    def __init__(self, fields, card_ord, question, special):
        self.fields, self.ord, self.question, self.special = fields, card_ord, question, special
        self.nonempty_used = False

    def value(self, name):
        if name in self.special:
            return self.special[name]
        return self.fields.get(name)


def render_nodes(nodes, ctx):
    out = []
    for node in nodes:
        kind = node[0]
        if kind == "text":
            out.append(node[1])
        elif kind == "section":
            _, name, negated, children = node
            val = ctx.value(name)
            filled = val is not None and not field_is_empty(val)
            if name in ctx.special:
                filled = bool(val)
            if filled != negated:
                out.append(render_nodes(children, ctx))
        else:
            out.append(render_field(node[1], ctx))
    return "".join(out)


def render_field(expr, ctx):
    parts = expr.split(":")
    name, filters = parts[-1], parts[:-1]
    if filters and filters[0] == "type":
        return "[[type:%s]]" % ":".join(filters[1:] + [name])
    val = ctx.value(name)
    if val is None:
        if filters and filters[0] in ("type",):
            pass
        else:
            return "{unknown field %s}" % html.escape(name)
    if name not in ctx.special and val is not None and not field_is_empty(val):
        ctx.nonempty_used = True
    text = val or ""
    for f in reversed(filters):
        text = apply_filter(f, text, name, ctx)
    return text


def apply_filter(f, text, name, ctx):
    if f == "text":
        return strip_html(text)
    if f in ("cloze", "cloze-only"):
        if f == "cloze-only":
            return cloze_only(text, ctx.ord + 1)
        return render_cloze(text, ctx.ord + 1, ctx.question)
    if f == "type":
        return "[[type:%s]]" % name
    if f == "hint":
        if field_is_empty(text):
            return ""
        import hashlib
        hid = hashlib.sha1(text.encode()).hexdigest()[:16]
        return ('\n<a class=hint href="#"\nonclick="this.style.display=\'none\';\ndocument.getElementById(\'hint%(i)s\').style.display=\'block\';\nreturn false;" draggable=false>\n%(n)s</a>\n'
                '<div id="hint%(i)s" class=hint style="display: none">%(t)s</div>\n') % {"i": hid, "n": html.escape(name), "t": text}
    if f in ("furigana", "kanji", "kana"):
        return re.sub(r" ?([^ >]+?)\[(.+?)\]", (lambda m: m.group(1)) if f == "kanji" else (lambda m: m.group(2)) if f == "kana"
                      else (lambda m: "<ruby><rb>%s</rb><rt>%s</rt></ruby>" % (m.group(1), m.group(2))), text)
    if f.startswith("tts"):
        return ""
    return text


# ------------------------------------------------------------------ Lückentext
def parse_cloze(text):
    """Baum aus Text und Lücken (auch verschachtelt)."""
    pos, stack = 0, [[]]
    opens = []  # (ordinals, start)
    i = 0
    while i < len(text):
        m = CLOZE_OPEN.match(text, i)
        if m:
            if i > pos:
                stack[-1].append(text[pos:i])
            ords = [int(x) for x in m.group(1).split(",")]
            stack.append([])
            opens.append(ords)
            i = pos = m.end()
            continue
        if text.startswith("}}", i) and opens:
            if i > pos:
                stack[-1].append(text[pos:i])
            children = stack.pop()
            ords = opens.pop()
            # Hinweis: letzter Textteil nach dem ersten '::' auf oberster Ebene
            hint = None
            if children and isinstance(children[-1], str) and "::" in children[-1]:
                last, hint = children[-1].split("::", 1)
                children[-1] = last
            stack[-1].append({"ords": ords, "children": children, "hint": hint})
            i = pos = i + 2
            continue
        i += 1
    if pos < len(text):
        stack[-1].append(text[pos:])
    # unvollständige Lücken als Text zurückgeben
    while len(stack) > 1:
        children = stack.pop()
        ords = opens.pop()
        stack[-1].append("{{c%s::" % ",".join(map(str, ords)))
        stack[-1].extend(children)
    return stack[0]


def cloze_numbers(text):
    out = set()
    for m in CLOZE_OPEN.finditer(text or ""):
        out.update(int(x) for x in m.group(1).split(","))
    return out


def _plain(children):
    return "".join(c if isinstance(c, str) else _plain(c["children"]) for c in children)


def _render_cloze_nodes(nodes, ord_, question, io):
    out = []
    for n in nodes:
        if isinstance(n, str):
            out.append(n)
            continue
        active = ord_ in n["ords"]
        inner = _render_cloze_nodes(n["children"], ord_, question, io)
        if io is not None or (n["children"] and isinstance(n["children"][0], str) and n["children"][0].startswith("image-occlusion:")):
            out.append(_render_io(_plain(n["children"]), active, question, n["ords"]))
            continue
        if active:
            if question:
                shown = "[%s]" % n["hint"] if n["hint"] else "[...]"
                original = _render_cloze_nodes(n["children"], ord_, False, None)
                out.append('<span class="cloze" data-cloze="%s" data-ordinal="%d">%s</span>' % (html.escape(original, quote=True), ord_, shown))
            else:
                out.append('<span class="cloze" data-ordinal="%d">%s</span>' % (ord_, inner))
        else:
            out.append('<span class="cloze-inactive" data-ordinal="%s">%s</span>' % (",".join(map(str, n["ords"])), inner))
    return "".join(out)


def _render_io(spec, active, question, ords):
    parts = spec.split(":")[1:]
    shape, props = parts[0], parts[1:]
    cls = "cloze" if active and question else "cloze-highlight" if active else "cloze-inactive"
    attrs = []
    for p in props:
        if "=" not in p:
            continue
        k, v = p.split("=", 1)
        if k == "oi":
            k = "occludeInactive"
        attrs.append('data-%s="%s"' % (k, html.escape(v, quote=True)))
    return '<div class="%s" data-ordinal="%s" data-shape="%s" %s ></div>' % (cls, ",".join(map(str, ords)), shape, " ".join(attrs))


def render_cloze(text, ord_, question):
    return _render_cloze_nodes(parse_cloze(text), ord_, question, None)


def cloze_only(text, ord_):
    found = []

    def walk(nodes):
        for n in nodes:
            if isinstance(n, dict):
                if ord_ in n["ords"]:
                    found.append(_plain(n["children"]))
                walk(n["children"])
    walk(parse_cloze(text))
    return ", ".join(found)


# ------------------------------------------------------------------ Karten
def render_card(notetype, fields, card_ord, deck_name="", tags=""):
    """Gibt (Frage-HTML, Antwort-HTML) wie Ankis card.question()/answer() zurück."""
    is_cloze = notetype.get("type") == 1
    tmpl = notetype["tmpls"][0 if is_cloze else card_ord]
    special = {"Tags": tags, "Type": notetype["name"], "Deck": deck_name, "Subdeck": deck_name.split("::")[-1],
               "Card": tmpl["name"], "CardFlag": ""}
    qctx = RenderContext(fields, card_ord, True, special)
    q = render_nodes(parse_template(tmpl["qfmt"]), qctx)
    if is_cloze and notetype.get("originalStockKind") != 6 and (card_ord + 1) not in _cloze_nums_in_card(notetype, fields):
        msg = "<div>Keine Lücke %d auf dieser Karte. Bitte eine Lücke ergänzen oder die Karte löschen.</div>" % (card_ord + 1)
        return "<style>%s</style>%s" % (notetype.get("css", ""), msg), "<style>%s</style>%s" % (notetype.get("css", ""), msg)
    front = re.sub(r"\[\[type:[^\]]+\]\]", "", q)
    actx = RenderContext(fields, card_ord, False, {**special, "FrontSide": front})
    a = render_nodes(parse_template(tmpl["afmt"]), actx)
    css = "<style>%s</style>" % notetype.get("css", "")
    return css + q, css + a


def _cloze_nums_in_card(notetype, fields):
    names = set(re.findall(r"\{\{[^}]*?cloze:([^}:]+)\}\}", notetype["tmpls"][0]["qfmt"]))
    nums = set()
    for n in names:
        def walk(nodes):
            for x in nodes:
                if isinstance(x, dict):
                    nums.update(x["ords"]); walk(x["children"])
        walk(parse_cloze(fields.get(n, "")))
    return nums


def template_nonempty(notetype, fields, ord_):
    tmpl = notetype["tmpls"][ord_]
    ctx = RenderContext(fields, ord_, True, {"Tags": "", "Type": "", "Deck": "", "Subdeck": "", "Card": "", "CardFlag": ""})
    render_nodes(parse_template(tmpl["qfmt"]), ctx)
    return ctx.nonempty_used


def card_ordinals(notetype, fields):
    """Welche Karten eine Notiz ergibt (wie Anki beim Hinzufügen)."""
    if notetype.get("type") == 1:
        qfmt = notetype["tmpls"][0]["qfmt"]
        names = set(re.findall(r"\{\{[^}]*?cloze:([^}:]+)\}\}", qfmt))
        nums = set()
        for n in names:
            nums |= cloze_numbers(fields.get(n, ""))
        return sorted(x - 1 for x in nums if x > 0)
    return [t["ord"] for t in notetype["tmpls"] if template_nonempty(notetype, fields, t["ord"])]


def typed_field(qfmt_rendered):
    m = re.search(r"\[\[type:([^\]]+)\]\]", qfmt_rendered)
    return m.group(1) if m else None


def typed_expected(notetype, fields, card_ord):
    q, _ = render_card(notetype, fields, card_ord)
    name = typed_field(q)
    if not name:
        return None
    if name.startswith("cloze:"):
        return strip_html(cloze_only(fields.get(name[6:], ""), card_ord + 1))
    if name not in fields:
        return None
    return strip_html(fields[name])


# ------------------------------------------------------------------ Eingetippte Antwort vergleichen (typeanswer.rs)
def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#x27;")


def compare_answer(expected, typed):
    import difflib, unicodedata
    exp = re.sub(r"\[sound:[^\]]+\]|\[anki:[^\]]+\]", "", expected or "")
    exp = re.sub(r"(?:\n|<br\s?/?>|</?div>)+", " ", exp, flags=re.I)
    exp = strip_html(exp).strip()
    if not typed:
        return "<code id=typeans>%s</code>" % _esc(exp)
    t, e = unicodedata.normalize("NFC", typed), unicodedata.normalize("NFC", exp)
    if t == e:
        return "<code id=typeans><span class=typeGood>%s</span></code>" % _esc(e)
    tt, et = [], []
    for tag, a1, a2, b1, b2 in difflib.SequenceMatcher(None, t, e).get_opcodes():
        ts, es = t[a1:a2], e[b1:b2]
        if tag == "equal":
            tt.append(("typeGood", ts)); et.append(("typeGood", es))
        elif tag == "delete":
            tt.append(("typeBad", ts))
        elif tag == "insert":
            tt.append(("typeMissed", "-" * len(es))); et.append(("typeMissed", es))
        else:
            tt.append(("typeBad", ts)); et.append(("typeMissed", es))

    def render(tokens):
        out = []
        for cls, text in tokens:
            if text and unicodedata.category(text[0]).startswith("M"):
                text = "\u00a0" + text
            out.append("<span class=%s>%s</span>" % (cls, _esc(text)))
        return "".join(out)
    return "<code id=typeans>%s<br><span id=typearrow>&darr;</span><br>%s</code>" % (render(tt), render(et))
