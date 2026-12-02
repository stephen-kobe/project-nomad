import urllib.request,xml.etree.ElementTree as ET,json,pathlib,time
base='http://127.0.0.1:28090'
with urllib.request.urlopen(base+'/catalog/v2/entries?count=100',timeout=30) as r:feed=ET.fromstring(r.read())
languages={};examples={}
for entry in feed:
 if not entry.tag.endswith('entry'):continue
 language=next((x.text for x in entry if x.tag.endswith('language')),None);languages[language]=languages.get(language,0)+1
 link=next((x.attrib.get('href') for x in entry if x.tag.endswith('link') and x.attrib.get('type')=='text/html'),None)
 if language in ['eng','fra'] and link and language not in examples:
  with urllib.request.urlopen(base+link,timeout=30) as r:body=r.read();assert r.status==200 and len(body)>100;examples[language]={'path':link,'status':r.status,'bytes':len(body)}
assert languages.get('eng')==35 and languages.get('fra')==9,languages
assert set(examples)=={'eng','fra'}
report={'state':'complete','checked_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'target':'VM restaurée, port local 28090 vers Kiwix 8090','languages':languages,'opened_contents':examples}
pathlib.Path(__file__).with_name('CONTENUS-KIWIX-VM.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
