from pathlib import Path
import tempfile,time,os
from server import Engine, SafeCard
from editor_bridge import NoteEditor
from documents_store import DocumentsStore
from planner_store import PlannerStore
from exams import ExamStore
from backup_manager import BackupManager
from restore_backup import restore
with tempfile.TemporaryDirectory() as d:
    p=Path(d);root=p/'AnkiEngine';e=Engine(root);pl=PlannerStore(root/'planer.sqlite3');docs=DocumentsStore(root/'module-dokumente.sqlite3');ex=ExamStore(root/'pruefungstraining.sqlite3',docs)
    pl.save(dict(schema=1,**{k:[] for k in ('tasks','deadlines','sessions','plans','slots','questions','notes','absences')},thesis={},focus='',palette='rose',font='baskerville',weekStart='2026-12-14'),0)
    folder=p/'Sicherungen';folder.mkdir()
    m=BackupManager(e,pl,docs,ex);m.configure({'folder':str(folder),'hours':1,'days':7,'automatic':True})
    manual=Path(m.create()['path']);m.tick();saved=list((folder/'Automatische Zwischenstände').glob('*.zip'));assert len(saved)==1
    old=saved[0];oldtime=time.time()-8*86400;os.utime(old,(oldtime,oldtime));os.utime(manual,(oldtime,oldtime))
    unfamiliar=old.parent/'Day-by-Day-Auto-other-2026-01-01_00-00-00-123456.zip';unfamiliar.write_text('leave');os.utime(unfamiliar,(oldtime,oldtime))
    m.cfg['last_auto']=0;m.tick()
    assert manual.exists() and not old.exists() and unfamiliar.exists()
    assert BackupManager(e,pl,docs,ex).status()['folder']==str(folder)
    try:restore(manual,root)
    except ValueError as err:assert 'läuft noch' in str(err)
    else:raise AssertionError('restore must not replace active database')
    for s in (pl,docs,ex):s.db.close()
    e.col.close();e.lock.close()
    previous=restore(manual,root);assert Path(previous).is_dir()
    e2=Engine(root);assert e2.col.db.scalar('select count(*) from cards')==0;e2.col.close();e2.lock.close()
print('PASS backup destination persistence, scheduled archive, retention isolation, live lock and verified offline restore')
with tempfile.TemporaryDirectory() as d:
    e=Engine(Path(d)/'a');ed=NoteEditor(e,SafeCard)
    parent=e.create_deck('Module::Seminar')['created']
    child=e.create_deck('Module::Seminar::Kapitel')['created']
    other=e.create_deck('Other')['created']
    typ=next(t for t in ed.catalog()['types'] if t['name']=='Basic')
    def add(did,title):
        result=ed.save({'deck_id':did,'type_id':typ['id'],'fields':{'Front':title,'Back':'A'},'tags':''})
        return e.col.get_note(int(result['note_id'])).card_ids()[0]
    a=add(parent,'Parent');b=add(child,'Child');c=add(other,'Other')
    r=e.start(child);e.answer(r['token'],4);e.pause()
    package=e.export_package(parent,True)
    en=Engine(Path(d)/'b');en.import_package(package)
    assert en.col.db.scalar('select count(*) from cards')==2
    assert en.col.db.scalar('select count(*) from revlog')==1
    en.col.close();en.lock.close();e.col.close();e.lock.close()
print('PASS selected Anki export imports exactly parent and child, with review history')
