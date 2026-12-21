"""Vergleicht die eigene Kartendarstellung mit Ankis Ausgabe (nach derselben Bereinigung)."""
import json, sys, re
sys.path.insert(0, "/home/claude/lernengine/py"); sys.path.insert(0, "/home/claude/day-by-day/engine")
import lernrender as R
from anki.collection import Collection
from server import SafeCard
src = sys.argv[1]
import shutil, tempfile
td = tempfile.mkdtemp(); shutil.copy2(src + "/collection.anki2", td + "/c.anki2")
col = Collection(td + "/c.anki2")
token = "T"
def media_url(name): return "/media/T/" + name
def clean(raw):
    raw = re.sub(r"\[sound:([^\]]+)\]", lambda m: '<audio src="%s"></audio>' % m.group(1), raw)
    raw = re.sub(r"\[\[type:[\s\S]*?\]\]", "", raw)
    p = SafeCard(media_url); p.feed(raw); p.close(); return "".join(p.out)
def clean_anki(raw, card, answer):
    av = {"q": card.question_av_tags(), "a": card.answer_av_tags() if answer else []}
    def rep(m):
        t = av[m[1]]; i = int(m[2])
        return '<audio src="%s"></audio>' % t[i].filename if i < len(t) else ""
    raw = re.sub(r"\[anki:play:([qa]):(\d+)\]", rep, raw)
    raw = re.sub(r"\[\[type:[\s\S]*?\]\]", "", raw)
    p = SafeCard(media_url); p.feed(raw); p.close(); return "".join(p.out)
ok = bad = 0; fails = []; ordok = 0; nnotes = 0
for nid in col.db.list("select id from notes"):
    note = col.get_note(nid); m = note.note_type(); fields = dict(note.items())
    mine_ords = R.card_ordinals(m, fields); anki_ords = sorted(c.ord for c in note.cards()); nnotes += 1
    if mine_ords == anki_ords: ordok += 1
    else: fails.append(("Karten", m["name"], mine_ords, anki_ords))
    for c in note.cards():
        q, a = R.render_card(m, fields, c.ord, col.decks.name(c.did), " ".join(note.tags))
        norm = lambda h: re.sub(r'hint[0-9a-f]{6,}', 'hintX', h)
        aq, aa = clean_anki(c.question(), c, False), clean_anki(c.answer(), c, True)
        if "No cloze" in aq and "Keine Lücke" in q: aq, aa = clean(q), clean(a)  # gewollt: deutsche Meldung statt Ankis englischer
        same = norm(clean(q)) == norm(aq) and norm(clean(a)) == norm(aa)
        anki_typed = None
        mm = re.search(r"\[\[type:([^\]]+)\]\]", c.render_output().question_text)
        if mm:
            nm = mm[1]; raw = col.extract_cloze_for_typing(fields.get(nm[6:], ""), c.ord + 1) if nm.startswith("cloze:") else fields.get(nm, "")
            from anki import card_rendering_pb2
            anki_typed = col._backend.strip_html(text=raw, mode=card_rendering_pb2.StripHtmlRequest.NORMAL).strip()
        same = same and (R.typed_expected(m, fields, c.ord) == anki_typed)
        exp = R.typed_expected(m, fields, c.ord)
        if same: ok += 1
        else:
            bad += 1
            if len(fails) < 6: fails.append((m["name"], c.ord, clean(a)[-300:], clean_anki(c.answer(), c, True)[-300:]))
print(json.dumps({"karten_gleich": ok, "karten": ok + bad, "notizen_kartenzahl_gleich": ordok, "notizen": nnotes, "beispiele": fails[:6]}, ensure_ascii=False, indent=1))
