import concurrent.futures,hashlib,json,pathlib,subprocess,urllib.request,os
ROOT=pathlib.Path(__file__).resolve().parent
apt=ROOT/'apt';(apt/'status-vide').write_text('')
(apt/'sources.list').write_text('deb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu resolute main universe\ndeb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu resolute-updates main universe\ndeb [arch=amd64 signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://security.ubuntu.com/ubuntu resolute-security main universe\n')
BASE=['-o','Dir::Etc::sourcelist='+str(apt/'sources.list'),'-o','Dir::Etc::sourceparts=-','-o','Dir::State::lists='+str(apt/'lists'),'-o','Dir::State::status='+str(apt/'status-vide'),'-o','Debug::NoLocking=true','-o','APT::Architecture=amd64']
def run(cmd,log):
 with (ROOT/log).open('w') as stream:subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,check=True)
def download(url,path):
 with urllib.request.urlopen(url,timeout=60) as source,path.open('wb') as target:
  while block:=source.read(4*1024*1024):target.write(block)
def cloud():
 base='https://cloud-images.ubuntu.com/releases/resolute/release/'
 for name in ['SHA256SUMS','SHA256SUMS.gpg','ubuntu-26.04-server-cloudimg-amd64.img']:
  print('Téléchargement VM :',name,flush=True);download(base+name,ROOT/'vm'/name)
 subprocess.run(['gpgv','--keyring','/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg',str(ROOT/'vm/SHA256SUMS.gpg'),str(ROOT/'vm/SHA256SUMS')],check=True)
 p=ROOT/'vm/ubuntu-26.04-server-cloudimg-amd64.img'
 wanted=next(line.split()[0] for line in (ROOT/'vm/SHA256SUMS').read_text().splitlines() if line.split()[-1].lstrip('*')==p.name)
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 assert h.hexdigest()==wanted
 print('Image Ubuntu : signature et empreinte vérifiées',flush=True)
def packages():
 run(['apt-get',*BASE,'update'],'apt-update.log');print('Métadonnées Ubuntu signées actualisées',flush=True)
 # libuuid1 et plusieurs outils déjà présents dans l’image Ubuntu ont des
 # dépendances de version exactes. Fournir la famille util-linux complète
 # permet sa mise à niveau cohérente hors ligne, même depuis une image plus ancienne.
 util_linux=['bsdextrautils','bsdutils','eject','fdisk','libblkid1','libfdisk1','libmount1','libsmartcols1','libuuid1','login','mount','rfkill','util-linux','util-linux-extra','uuid-runtime']
 sets=[('prerequis-offline/debs',['docker.io=29.1.3-0ubuntu4.1','docker-compose-v2=2.40.3+ds1-0ubuntu1','containerd=2.2.2-0ubuntu1.2','runc=1.4.0-0ubuntu1','python3','tar','coreutils','iproute2','iptables','ca-certificates','apparmor','pigz','xz-utils','kmod','libc6-dev',*util_linux]),('outils/debs',['qemu-system-x86','qemu-utils','genisoimage'])]
 for folder,pkgs in sets:
  directory=ROOT/folder;directory.mkdir(parents=True,exist_ok=True)
  run(['apt-get',*BASE,'-o','Dir::Cache::archives='+str(directory),'--download-only','--no-install-recommends','-y','install',*pkgs],folder.replace('/','-')+'.log')
  print('Dépendances téléchargées :',folder,flush=True)
if __name__=='__main__':
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
  for f in [pool.submit(packages),pool.submit(cloud)]:f.result()
 print('Préparation terminée',flush=True)
