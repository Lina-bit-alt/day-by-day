"""Zitierstil für Zotero wählbar (Zotero simuliert)."""
import json
import zotero_bridge as z
calls=[]
def fake(path,params):
    calls.append(params)
    if params.get("format")=="json" and path.count("/")==2:return json.dumps({"data":{"name":"Arbeit"}})
    if params.get("format")=="json":return json.dumps([{"key":"ITEM0001","data":{"itemType":"journalArticle"}}]) if params.get("start",0)==0 else "[]"
    return '<div class="csl-bib-body"><div class="csl-entry">Müller, A. (2024). <i>Titel</i>.</div></div>'
r=z.bibliography("ABCD1234","deutsche-gesellschaft-fur-psychologie",fake)
assert r["style"]=="deutsche-gesellschaft-fur-psychologie" and r["label"]=="DGPs (Psychologie)" and calls[-1]["style"]==r["style"] and len(r["entries"])==1
assert z.bibliography("ABCD1234",fetch=fake)["style"]=="apa"
for bad in ("Bad Style","../x",""*0+"a"):
    try:z.bibliography("ABCD1234",bad,fake)
    except ValueError:pass
    else:raise AssertionError(bad)
print("PASS: Zitierstil wird an Zotero übergeben, Standard APA 7, ungültige IDs abgelehnt.")
