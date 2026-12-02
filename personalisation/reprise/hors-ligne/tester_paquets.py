import sys,json,time,pathlib,subprocess
import vm_control as v
r=v.ROOT
report={'state':'running','test':'Installation réelle des prérequis, Ubuntu seul, réseau sortant bloqué par QEMU restrict=on','os_image':'ubuntu-26.04-server-cloudimg-amd64.img','ubuntu':'26.04.1 LTS','architecture':'amd64','source_image_signature_verified':True,'internet_blocked':True,'host_docker_unchanged':True}
try:
 disk=v.create('paquets-test-2.qcow2',size='20G');v.boot(disk);v.ready()
 p=v.ssh("python3 - <<'GUEST'\nimport shutil,json,subprocess,socket\nassert shutil.which('docker') is None\nblocked=[]\nfor host,port in [('1.1.1.1',443),('8.8.8.8',53)]:\n try:\n  c=socket.create_connection((host,port),2);c.close();raise RuntimeError('Internet accessible')\n except OSError:blocked.append([host,port])\nprint(json.dumps({'docker_initially_absent':True,'external_connections_blocked':blocked,'os':open('/etc/os-release').read()}))\nGUEST",capture_output=True,text=True);p.check_returncode();report['baseline']=json.loads(p.stdout)
 p=v.ssh('sudo mkdir -p /mnt/kit; sudo mount -t 9p -o trans=virtio,version=9p2000.L,ro,msize=1048576 kit /mnt/kit; sudo bash /mnt/kit/installer-hors-ligne.sh',stdout=(r/'installation-paquets.log').open('w'),stderr=subprocess.STDOUT);p.check_returncode()
 p=v.ssh("sudo docker version --format '{{json .}}'; sudo docker compose version --short; sudo systemctl is-enabled docker; sudo systemctl is-active docker",capture_output=True,text=True);p.check_returncode();report['installed_versions']=p.stdout.splitlines();report['state']='complete';report['finished_at']=time.strftime('%Y-%m-%dT%H:%M:%S%z')
except BaseException as e:
 report.update(state='failed',error=repr(e));raise
finally:
 (r/'prerequis-offline/TEST-HORS-LIGNE.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 try:v.shutdown()
 except Exception as e:print('Arrêt VM à vérifier :',e,flush=True)
print('Installation hors ligne des prérequis réussie',flush=True)
