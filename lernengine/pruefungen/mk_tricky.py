import sys, shutil
from pathlib import Path
from anki.collection import Collection
d=Path('/tmp/le/tricky'); shutil.rmtree(d,ignore_errors=True); d.mkdir()
col=Collection(str(d/'collection.anki2'))
mm=col.models
m=mm.new('Spezial'); 
for f in ['Wort','Bedeutung','Beispiel','Bild','Hinweis']: mm.add_field(m,mm.new_field(f))
t1=mm.new_template('Vorwärts'); t1['qfmt']='{{Wort}}{{#Beispiel}}<div class=ex>{{Beispiel}}</div>{{/Beispiel}}{{^Bild}}<i>kein Bild</i>{{/Bild}} {{hint:Hinweis}} <small>{{Deck}} / {{Subdeck}} / {{Card}} / {{Type}}</small>'
t1['afmt']='{{FrontSide}}<hr id=answer>{{Bedeutung}} {{text:Beispiel}} {{Tags}}'
t2=mm.new_template('Rückwärts'); t2['qfmt']='{{#Bild}}{{Bild}}{{/Bild}}{{#Bedeutung}}{{Bedeutung}}{{/Bedeutung}}'; t2['afmt']='{{FrontSide}}<hr>{{Wort}}'
t3=mm.new_template('Eintippen'); t3['qfmt']='{{Wort}} {{type:Bedeutung}}'; t3['afmt']='{{Wort}}<hr id=answer>{{type:Bedeutung}}'
for t in (t1,t2,t3): mm.add_template(m,t)
mm.add(m)
did=col.decks.id('A::B::C')
def add(**f):
    n=col.new_note(mm.by_name('Spezial'))
    for k,v in f.items(): n[k]=v
    n.tags=['x','y::z']; col.add_note(n,did)
add(Wort='Haus',Bedeutung='house',Beispiel='Das <b>Haus</b> ist &amp; groß',Bild='',Hinweis='Gebäude')
add(Wort='Baum',Bedeutung='',Beispiel='',Bild='<img src="b.png">',Hinweis='')
add(Wort='Leer',Bedeutung='<br>',Beispiel='<div></div>',Bild=' ',Hinweis='')
cz=mm.by_name('Cloze')
for t in ['{{c1,2::Mehrfach}} und {{c3::A::Tipp}} {{c3::B}}','Nur {{c2::zwei}}','{{c1::<b>fett</b> Text}} mit Bild <img src="x.png">','kaputt {{c1::offen']:
    n=col.new_note(cz); n['Text']=t; n['Back Extra']='e'; 
    try: col.add_note(n,did)
    except Exception as e: print('skip',e)
tc=mm.copy(cz,add=False); tc['name']='Cloze tippen'; tc['id']=0; tc['tmpls'][0]['qfmt']='{{cloze:Text}}{{type:cloze:Text}}'; tc['tmpls'][0]['afmt']='{{cloze:Text}}<br>{{type:cloze:Text}}'; mm.add(tc)
n=col.new_note(mm.by_name('Cloze tippen')); n['Text']='Die {{c1::Hauptstadt}} ist {{c2::Berlin}}'; col.add_note(n,did)
print(col.card_count()); col.close()
