"""Regression tests using Anki 26.11, with disposable collection and real IO API."""
import tempfile, base64
from pathlib import Path
from server import Engine, SafeCard
from editor_bridge import NoteEditor

with tempfile.TemporaryDirectory() as td:
    e=Engine(Path(td)); ed=NoteEditor(e,SafeCard)
    typ=next(t for t in ed.catalog()['types'] if t['special']=='io')
    did=e.create_deck('Bildverdeckung::Seminar')['created']
    upload=ed.upload({'name':'test.png','data':'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9l2p8AAAAASUVORK5CYII='})
    rect={'shape':'rect','x':10,'y':20,'w':30,'h':10,'group':1}
    ellipse={'shape':'ellipse','x':40,'y':50,'w':10,'h':20,'group':2}
    poly={'shape':'polygon','x':20,'y':5,'w':10,'h':15,'group':2,'points':[[0,0],[100,0],[50,100]]}
    data={'deck_id':did,'type_id':typ['id'],'fields':{'Occlusion':'','Image':'','Header':'Lernbild','Back Extra':'Zusatz','Comments':'Privat'},'tags':'VL1','io':{'name':upload['name'],'mode':'all','masks':[rect,ellipse,poly]}}
    preview=ed.preview(data);assert preview['total']==2 and [c['ordinal'] for c in preview['cards']]==[0,1]
    result=ed.save(data);assert result['saved'] and result['created']==2
    n=e.col.get_note(int(result['note_id']))
    native=e.col.get_image_occlusion_note(n.id)
    assert not native.error and native.note.occlude_inactive
    assert sorted(g.ordinal for g in native.note.occlusions)==[1,2]
    # The backend may return groups in arbitrary order; verify each group's identity.
    shapes={g.ordinal:sorted(s.shape for s in g.shapes) for g in native.note.occlusions}
    assert shapes=={1:['rect'],2:['ellipse','polygon']},shapes
    assert native.note.header=='Lernbild' and native.note.back_extra=='Zusatz'
    assert n['Comments']=='Privat'
    # Make the first card a real reviewed card; then modify/move masks in-place.
    ids={c.ord:c.id for c in n.cards()}
    r=e.start(did)
    while r['status']=='card':
        r=e.answer(r['token'],4)
    e.pause()
    old=e.col.get_card(ids[0]);history=e.history(old.id)
    edit=ed.read(ids[0]);assert edit['max_ordinal']==1
    edit['io']={'name':upload['name'],'mode':'one','masks':[{**rect,'x':15},{**ellipse,'group':1}]}
    # Grouping collapses the second card: no mutation until confirmation.
    before=e.col.get_note(n.id)['Occlusion']
    warning=ed.save(edit);assert not warning['saved'] and warning['requires_empty_confirmation']
    assert e.col.get_note(n.id)['Occlusion']==before and len(e.col.get_note(n.id).cards())==2
    saved=ed.save({**edit,'allow_empty_removal':True})
    assert saved['saved'] and saved['cards']==1 and saved['created']==0
    now=e.col.get_card(ids[0]);assert now.id==old.id and now.due==old.due and now.ivl==old.ivl and e.history(now.id)==history
    native=e.col.get_image_occlusion_note(n.id)
    assert not native.error and not native.note.occlude_inactive
    assert len(native.note.occlusions)==1 and len(native.note.occlusions[0].shapes)==2
    # Ungroup as a NEW ordinal, leaving original card ID and history untouched.
    edit=ed.read(ids[0]);edit['io']={'name':upload['name'],'mode':'one','masks':[{**rect,'x':15},{**ellipse,'group':3}]}
    saved=ed.save(edit);assert saved['saved'] and saved['cards']==2 and saved['created']==1
    n=e.col.get_note(n.id);assert sorted(c.ord for c in n.cards())==[0,2]
    assert e.col.get_card(ids[0]).due==old.due and e.history(ids[0])==history
    # Export and reimport through Anki itself.
    export=e.export_package();e.col.close();e.lock.close()
    dest=Engine(Path(td)/'restore');dest.import_package(export)
    ids2=dest.col.find_cards('deck:"Bildverdeckung::Seminar"')
    assert len(ids2)==2
    note=dest.col.get_card(ids2[0]).note();native=dest.col.get_image_occlusion_note(note.id)
    assert not native.error and sorted(x.ordinal for x in native.note.occlusions)==[1,3]
    assert native.note.image_file_name and len(native.note.image_data)>0
    assert dest.history(ids[0])==history
    dest.col.close();dest.lock.close()
print('PASS: native shape metadata, group count, two modes, preview, confirm empty-card deletion, retained IDs/history, new ordinal, APKG round trip.')
