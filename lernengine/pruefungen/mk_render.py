import sys, shutil, json
sys.path.insert(0,'/home/claude/day-by-day/engine')
from pathlib import Path
d=Path('/tmp/le/rend/data'); shutil.rmtree(d,ignore_errors=True)
from server import Engine, SafeCard
from editor_bridge import NoteEditor
e=Engine(d); col=e.col; ed=NoteEditor(e,SafeCard)
cat=ed.catalog(); T={t['name']:t for t in cat['types']}
did=col.decks.id('Test::Sub')
png=bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000""1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
img=col.media.write_data('bild.png',png); col.media.write_data('ton.mp3',b'ID3x')
def add(tn,fields,tags=''):
    m=col.models.get(int(T[tn]['id'])); n=col.new_note(m)
    for k,v in fields.items(): n[k]=v
    n.tags=tags.split(); col.add_note(n,did); return n
add('Basic',{'Front':'Was ist <b>das</b>?','Back':'Ein <i>Test</i> [sound:ton.mp3] <img src="bild.png">'},'a b')
add('Basic (and reversed card)',{'Front':'Hund','Back':'dog'})
add('Basic (optional reversed card)',{'Front':'Katze','Back':'cat','Add Reverse':'y'})
add('Basic (optional reversed card)',{'Front':'Maus','Back':'mouse','Add Reverse':''})
add('Basic (type in the answer)',{'Front':'Hauptstadt?','Back':'Berlin'})
add('Cloze',{'Text':'Die {{c1::Synapse}} überträgt {{c2::Signale::Was?}} und {{c1::Reize}}. Formel \\(x^2\\)','Back Extra':'Extra <br>Info'})
add('Cloze',{'Text':'Verschachtelt {{c1::außen {{c2::innen}} weiter}} Ende','Back Extra':''})
add('Day by Day · Multiple Choice',{'Question':'Welche?','Options':'A<br>B<br>C','Correct':'1, 3','Explanation':'Weil'})
io=ed.image_masks({'name':img,'mode':'one','masks':[{'group':1,'shape':'rect','x':10,'y':10,'w':20,'h':20},{'group':2,'shape':'ellipse','x':50,'y':50,'w':20,'h':10},{'group':2,'shape':'polygon','x':5,'y':60,'w':30,'h':30,'points':[[0,0],[100,0],[50,100]]}]})
add('Image Occlusion',{'Occlusion':io['Occlusion'],'Image':io['Image'],'Header':'Kopf','Back Extra':'Rück','Comments':''})
io2=ed.image_masks({'name':img,'mode':'all','masks':[{'group':1,'shape':'rect','x':10,'y':10,'w':20,'h':20},{'group':2,'shape':'rect','x':60,'y':10,'w':20,'h':20}]})
add('Image Occlusion',{'Occlusion':io2['Occlusion'],'Image':io2['Image'],'Header':'','Back Extra':'','Comments':''})
out=[]
for cid in col.db.list('select id from cards order by id'):
    c=col.get_card(cid)
    out.append({'id':cid,'ord':c.ord,'type':c.note().note_type()['name'],'q_raw':c.question(),'a_raw':c.answer(),'q':e.clean_html(c.question(),c),'a':e.clean_html(c.answer(),c,True),'typed':e.typed_expected(c)})
json.dump(out,open('/tmp/le/rend/out.json','w'),ensure_ascii=False,indent=1)
print(len(out))
col.close()
