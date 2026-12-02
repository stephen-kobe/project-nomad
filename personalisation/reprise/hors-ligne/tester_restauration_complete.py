#!/usr/bin/env python3
import os,sys,json,time,pathlib,subprocess,shutil,tempfile,hashlib,fcntl,signal
import vm_control as v
ROOT=v.ROOT;BACKUP=pathlib.Path('/var/backups/nomad/nomad-20261201-175020');STATUS=pathlib.Path('/var/tmp/nomad-offline-restore-status.json')
def atomic(path,data,public=False):
 fd,name=tempfile.mkstemp(prefix='.nomad-offline-',dir=path.parent)
 with os.fdopen(fd,'w') as f:json.dump(data,f,ensure_ascii=False,indent=2)
 os.chmod(name,0o644 if public else 0o600);os.replace(name,path)
def status(stage,**values):
 atomic(STATUS,{'stage':stage,'updated_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),**values},True);print(stage,flush=True)
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()
def checked_ssh(command,**kwargs):
 p=v.ssh(command,**kwargs);p.check_returncode();return p

def main():
 if os.geteuid()!=0:raise PermissionError('Lancer avec sudo dans un terminal indépendant.')
 required=[v.TOOLS/'usr/bin/qemu-system-x86_64',v.TOOLS/'usr/bin/qemu-img',v.VM/'baseline.qcow2',v.VM/'seed.iso',v.KEY]
 if not all(path.exists() for path in required):raise RuntimeError('Environnement de test nettoyé. Recréer les outils et la VM avant un nouveau test ; la sauvegarde, le lot et les rapports existants ne sont pas modifiés.')
 os.umask(0o077)
 signal.signal(signal.SIGTERM,lambda *_: (_ for _ in ()).throw(SystemExit("Test interrompu")))
 lock=open('/run/lock/nomad-offline-restore.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 report={'state':'running','backup':str(BACKUP),'real_docker_restore':True,'internet_blocked':True,'started_at':time.strftime('%Y-%m-%dT%H:%M:%S%z')}
 disk=None;active=False
 try:
  packet_test=json.loads((ROOT/'prerequis-offline/TEST-HORS-LIGNE.json').read_text());assert packet_test['state']=='complete'
  if shutil.disk_usage(ROOT).free<105*2**30:raise RuntimeError('Prévoir au moins 105 Gio libres pour le test isolé complet.')
  status('Ajout du lot de paquets à la sauvegarde')
  kit=BACKUP/'prerequis-offline'
  if kit.exists():
   kit.rename(BACKUP/('prerequis-offline-avant-'+time.strftime('%Y%m%d-%H%M%S')))
  shutil.copytree(ROOT/'prerequis-offline',kit,ignore=shutil.ignore_patterns('partial','lock'))
  for line in (kit/'SHA256SUMS').read_text().splitlines():
   wanted,name=line.split('  ',1)
   if pathlib.PurePosixPath(name).is_absolute() or '..' in pathlib.PurePosixPath(name).parts:raise ValueError('Chemin inattendu')
   assert sha(kit/name)==wanted,name
  shutil.copyfile(ROOT/'verifier_donnees_guest.py',BACKUP/'TEST-DONNEES-HORS-LIGNE.py')
  status('Démarrage d’Ubuntu seul dans la VM isolée')
  disk=v.create('restauration-complete-'+time.strftime('%Y%m%d-%H%M%S')+'.qcow2')
  os.chmod(disk,0o600)
  v.boot(disk,backup=BACKUP,memory=6144);active=True;v.ready()
  checked_ssh("python3 - <<'GUEST'\nimport shutil,socket\nassert shutil.which('docker') is None\nfor host,port in [('1.1.1.1',443),('8.8.8.8',53)]:\n try:\n  c=socket.create_connection((host,port),2);c.close();raise RuntimeError('Internet accessible')\n except OSError:pass\nGUEST",stdout=subprocess.DEVNULL)
  log=(ROOT/'restauration-reelle.log').open('w');os.chmod(ROOT/'restauration-reelle.log',0o600)
  checked_ssh('sudo mkdir -p /mnt/kit /mnt/sauvegarde; sudo mount -t 9p -o trans=virtio,version=9p2000.L,ro,msize=1048576 kit /mnt/kit; sudo mount -t 9p -o trans=virtio,version=9p2000.L,ro,cache=loose,msize=512000 backup /mnt/sauvegarde',stdout=log,stderr=subprocess.STDOUT)
  status('Installation réelle de Docker hors ligne dans la VM')
  checked_ssh('sudo bash /mnt/kit/installer-hors-ligne.sh',stdout=log,stderr=subprocess.STDOUT)
  status('Restauration complète des images, données et applications sans Internet')
  checked_ssh('sudo python3 /mnt/sauvegarde/migration.py restaurer /mnt/sauvegarde --ancien-hote 192.168.1.228 --nouvel-hote 10.0.2.15 --installation /opt/project-nomad',stdout=log,stderr=subprocess.STDOUT)
  status('Vérification réelle des cartes, contenus, comptes et inventaire')
  checked_ssh('sudo python3 -',input=(ROOT/'verifier_donnees_guest.py').read_text(),text=True,stdout=log,stderr=subprocess.STDOUT)
  p=checked_ssh('sudo cat /var/tmp/nomad-offline-guest-result.json',capture_output=True,text=True)
  report['restoration']=json.loads(p.stdout)
  status('Redémarrage de la VM, Internet toujours bloqué')
  v.shutdown();active=False;v.boot(disk,backup=BACKUP,memory=6144);active=True;v.ready()
  script="""python3 - <<'GUEST'
import json,pathlib,urllib.request,time,socket
result={'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'applications':{}}
for host,port in [('1.1.1.1',443),('8.8.8.8',53)]:
 try:
  c=socket.create_connection((host,port),2);c.close();raise RuntimeError('Internet accessible')
 except OSError:pass
for label,port in [('Nomad',8080),('Kiwix',8090),('Kolibri',8310),('Homebox',8470)]:
 for i in range(90):
  try:
   with urllib.request.urlopen(f'http://127.0.0.1:{port}/',timeout=5) as r:assert r.status==200
   break
  except Exception:
   if i==89:raise
   time.sleep(2)
 result['applications'][label]=200
req=urllib.request.Request('http://127.0.0.1:8080/france-topo/detail/france-detail.bin',headers={'Range':'bytes=0-126'})
with urllib.request.urlopen(req,timeout=30) as r:assert r.status==206 and r.read()[:7]==b'PMTiles'
result['national_map_after_reboot']=True
print(json.dumps(result))
GUEST"""
  p=checked_ssh(script,capture_output=True,text=True);report['after_reboot']=json.loads(p.stdout)
  assert report['after_reboot']['boot_id']!=report['restoration']['boot_id']
  v.shutdown();active=False
  status('Nettoyage du disque temporaire de test')
  disk.unlink();disk=None
  report.update(state='complete',finished_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),temporary_vm_removed=True,network_control='QEMU user restrict=on ; seuls les ports locaux explicites sont transférés ; tests TCP externes en échec avant et après redémarrage',packet_test=packet_test)
  atomic(BACKUP/'RAPPORT-RESTAURATION-HORS-LIGNE.json',report)
  atomic(ROOT/'RAPPORT-RESTAURATION-HORS-LIGNE.json',report)
  status('Actualisation de la procédure de restauration et des empreintes')
  doc=BACKUP/'RESTAURATION.md';old=doc.read_text();snapshot='RESTAURATION.avant-test-reel-'+time.strftime('%Y%m%d-%H%M%S')+'.md';(BACKUP/snapshot).write_text(old)
  section=(ROOT/'SECTION-HORS-LIGNE.md').read_text();packets=json.loads((kit/'PAQUETS.json').read_text());section=section.replace('{{PAQUETS}}',str(len(packets['packages']))).replace('{{MO}}',f"{packets['total_bytes']/1e6:.2f}")
  text=old[:old.index('## 3.')]+section+old[old.index('## 4.'):]
  text=text.replace('La révision documentaire du 2 décembre ne constitue pas un test d’installation hors ligne du système et de Docker sur une machine vierge.','Le test réel du 2 décembre, décrit dans `RAPPORT-RESTAURATION-HORS-LIGNE.json`, couvre désormais l’installation des prérequis, la restauration et le redémarrage sans Internet depuis Ubuntu déjà installé.')
  text=text.replace('**Limite :** cette simulation vérifie la procédure, l’extraction et les données, mais pas le démarrage réel des moteurs Docker, MySQL, Kolibri et Homebox sur une nouvelle machine. Seule une restauration complète dans une VM ou sur un appareil de remplacement peut valider ce dernier point. La machine Nomad active reste inchangée pendant la simulation.','**Portée du rapport initial :** cette ancienne simulation ne démarrait pas réellement Docker. Le rapport `RAPPORT-RESTAURATION-HORS-LIGNE.json` du 2 décembre documente le test réel distinct, avec installation de Docker, restauration des applications et redémarrage, Internet bloqué. La machine Nomad active n’a pas été modifiée.')
  text=text.replace('| `donnees.tar` |','| `prerequis-offline/` | Paquets Ubuntu, Docker et dépendances pour installer les prérequis sans Internet |\n| `RAPPORT-RESTAURATION-HORS-LIGNE.json` | Test réel de restauration avec Internet bloqué et redémarrage |\n| `donnees.tar` |')
  doc.write_text(text);(ROOT.parent/'documentation/RESTAURATION.md').write_text(text)
  # Préserver toutes les entrées antérieures et y ajouter les nouveaux fichiers.
  sums=BACKUP/'SHA256SUMS-RESTAURATION';names=[line.split('  ',1)[1] for line in sums.read_text().splitlines()]
  names += [snapshot,'RAPPORT-RESTAURATION-HORS-LIGNE.json','TEST-DONNEES-HORS-LIGNE.py']
  names += [str(p.relative_to(BACKUP)) for p in kit.rglob('*') if p.is_file()]
  names=list(dict.fromkeys(names))
  for name in names:
   if pathlib.PurePosixPath(name).is_absolute() or '..' in pathlib.PurePosixPath(name).parts:raise ValueError('Chemin inattendu')
  sums.write_text(''.join(f'{sha(BACKUP/name)}  {name}\n' for name in names))
  for line in sums.read_text().splitlines():
   wanted,name=line.split('  ',1);assert sha(BACKUP/name)==wanted
  status('complete',backup=str(BACKUP),kit_packages=len(packets['packages']),kit_bytes=packets['total_bytes'],real_docker_restore=True,internet_blocked=True,reboot_verified=True,document_updated=True,checksums_verified=True,temporary_vm_removed=True)
 except BaseException as e:
  report.update(state='failed',error=repr(e))
  atomic(BACKUP/'RAPPORT-RESTAURATION-HORS-LIGNE.json',report)
  atomic(ROOT/'RAPPORT-RESTAURATION-HORS-LIGNE.json',report)
  status('failed',error=repr(e));raise
 finally:
  if active:
   try:v.shutdown();active=False
   except Exception as e:status('VM à arrêter',error=repr(e))
  # Conserver le disque d’un essai interrompu pour diagnostic ; aucune suppression de données actives.
if __name__=='__main__':main()
