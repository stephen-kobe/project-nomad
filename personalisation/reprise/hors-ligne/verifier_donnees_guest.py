import json,pathlib,urllib.request,sqlite3,tarfile,tempfile,shutil,hashlib,time,socket,subprocess,os,contextlib
ROOT=pathlib.Path('/opt/project-nomad');BACKUP=pathlib.Path('/mnt/sauvegarde')
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()
def get(url,headers={}):
 with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=30) as r:return r.status,r.read()
for host,port in [('1.1.1.1',443),('8.8.8.8',53)]:
 try:
  s=socket.create_connection((host,port),2);s.close();raise RuntimeError('Accès externe ouvert')
 except OSError:pass
report={'state':'running','internet_blocked':True,'real_restore':True,'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'applications':{}}
for label,port in [('Nomad',8080),('Kiwix',8090),('Kolibri',8310),('Homebox',8470)]:
 for attempt in range(90):
  try:
   status,_=get(f'http://127.0.0.1:{port}/');assert status==200;break
  except Exception:
   if attempt==89:raise
   time.sleep(2)
 report['applications'][label]=status
installed=json.loads((ROOT/'storage/maps/france-topo/detail/installed.json').read_text());archive=ROOT/'storage/maps/france-topo/detail/france-detail.bin'
assert sha(archive)==installed['archive']['sha256']
for name,ref in installed['assets'].items():assert sha(ROOT/'storage/maps/france-topo'/name)==ref['sha256']
terrain=list((ROOT/'storage/maps/france-topo/dem').glob('*/*/*.webp'));assert len(terrain)==installed['total_terrain_tiles'];assert sum(p.stat().st_size for p in terrain)==installed['total_terrain_bytes']
status,data=get('http://127.0.0.1:8080/france-topo/detail/france-detail.bin',{'Range':'bytes=7000000000-7000000126'})
with archive.open('rb') as f:f.seek(7000000000);assert status==206 and data==f.read(127)
expected=json.loads((BACKUP/'verification.json').read_text());zims=list((ROOT/'storage/zim').glob('*.zim'));assert len(zims)==expected['zim_files']
report.update(zim_files=len(zims),terrain_tiles=len(terrain),national_map_sha256_verified=True)
# Comparer les lignes des comptes et de l’inventaire à la base archivée, sans révéler leurs valeurs.
def tables(path,chosen):
 result={}
 with contextlib.closing(sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True)) as con:
  assert con.execute('PRAGMA quick_check').fetchall()==[('ok',)]
  actual={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
  for name in sorted(actual & chosen):
   rows=con.execute('SELECT * FROM "'+name.replace('"','""')+'"').fetchall()
   payload=sorted(json.dumps(row,default=str,ensure_ascii=False) for row in rows)
   result[name]={'rows':len(rows),'sha256':hashlib.sha256(json.dumps(payload,ensure_ascii=False).encode()).hexdigest()}
 return result
selected={'storage/homebox/homebox.db':{'users','items','entities','tags','labels','locations','attachments','groups'},'storage/kolibri-gen2/db.sqlite3':{'kolibriauth_facilityuser','kolibriauth_facility','content_contentnode'}}
with tempfile.TemporaryDirectory(prefix='nomad-account-compare-') as tmp:
 tmp=pathlib.Path(tmp)
 with tarfile.open(BACKUP/'donnees.tar','r:') as tar:
  for member in tar:
   name=str(pathlib.PurePosixPath(member.name))
   for database in selected:
    if name in [database,database+'-wal',database+'-shm'] and member.isfile():
     target=tmp/name;target.parent.mkdir(parents=True,exist_ok=True)
     with tar.extractfile(member) as source,target.open('wb') as output:shutil.copyfileobj(source,output)
 report['accounts_and_inventory']={}
 for name,chosen in selected.items():
  old=tables(tmp/name,chosen);new=tables(ROOT/name,chosen);assert old==new,(name,'Comptes ou inventaire différents')
  assert old,(name,'Aucune table vérifiée');report['accounts_and_inventory'][name]=new
# Ouvrir réellement la base MySQL démarrée.
meta=json.loads((BACKUP/'manifest.json').read_text());mysql=next(c for c in meta['containers'] if c['Name']=='/nomad_mysql');env=dict(x.split('=',1) for x in mysql['Config']['Env'] if '=' in x)
client_env=os.environ.copy();client_env['MYSQL_PWD']=env['MYSQL_ROOT_PASSWORD']
value=subprocess.check_output(['docker','exec','-e','MYSQL_PWD','nomad_mysql','mysql','-uroot','--batch','--skip-column-names','-e',"SELECT COUNT(*) FROM information_schema.tables WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')"],env=client_env,text=True)
report['mysql_application_tables']=int(value.strip());assert report['mysql_application_tables']>0
inspect=json.loads(subprocess.check_output(['docker','inspect',*[c['Name'].lstrip('/') for c in meta['containers']]],text=True))
report['containers']={c['Name']:{'running':c['State']['Running'],'restart_policy':c['HostConfig']['RestartPolicy']['Name']} for c in inspect}
for old in meta['containers']:
 if old['State']['Running']:assert report['containers'][old['Name']]['running'],old['Name']
report['state']='complete';pathlib.Path('/var/tmp/nomad-offline-guest-result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print('Données, comptes, inventaire et applications validés hors ligne',flush=True)
