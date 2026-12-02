import json,os,pathlib,subprocess,time,socket
ROOT=pathlib.Path(__file__).resolve().parent
VM=ROOT/'vm';TOOLS=ROOT/'outils/root';KEY=VM/'cle-test';PORT=22228
ENV={**os.environ,'LD_LIBRARY_PATH':str(TOOLS/'usr/lib/x86_64-linux-gnu'),'QEMU_MODULE_DIR':str(TOOLS/'usr/lib/x86_64-linux-gnu/qemu')}
def tool(name,*args,**kwargs):return subprocess.run([str(TOOLS/'usr/bin'/name),*map(str,args)],env=ENV,check=True,**kwargs)
def ssh(command,**kwargs):
 return subprocess.run(['ssh','-i',str(KEY),'-p',str(PORT),'-o','BatchMode=yes','-o','StrictHostKeyChecking=accept-new','-o','UserKnownHostsFile="'+str(VM/'known_hosts')+'"','-o','ConnectTimeout=5','nomadtest@127.0.0.1',command],**kwargs)
def initialize():
 if not KEY.exists():subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(KEY)],check=True)
 seed=VM/'seed';seed.mkdir(exist_ok=True)
 (seed/'meta-data').write_text('instance-id: nomad-offline-20261202\nlocal-hostname: nomad-offline-test\n')
 (seed/'user-data').write_text('#cloud-config\nusers:\n  - name: nomadtest\n    groups: [sudo]\n    sudo: ALL=(ALL) NOPASSWD:ALL\n    shell: /bin/bash\n    ssh_authorized_keys:\n      - '+KEY.with_suffix('.pub').read_text().strip()+'\npackage_update: false\npackage_upgrade: false\nssh_pwauth: false\n')
 (seed/'network-config').write_text('version: 2\nethernets:\n  lan:\n    match:\n      macaddress: "52:54:00:12:34:56"\n    set-name: ens2\n    addresses: [10.0.2.15/24]\n    routes:\n      - to: default\n        via: 10.0.2.2\n    nameservers:\n      addresses: [10.0.2.3]\n    optional: true\n')
 tool('genisoimage','-quiet','-output',VM/'seed.iso','-volid','cidata','-joliet','-rock',seed/'user-data',seed/'meta-data',seed/'network-config')
 if not (VM/'baseline.qcow2').exists():tool('qemu-img','create','-q','-f','qcow2','-F','qcow2','-b',VM/'ubuntu-26.04-server-cloudimg-amd64.img',VM/'baseline.qcow2','16G')
def create(name,base='baseline.qcow2',size='160G'):
 target=VM/name
 if target.exists():raise FileExistsError(target)
 tool('qemu-img','create','-q','-f','qcow2','-F','qcow2','-b',VM/base,target,size)
 return target
def boot(disk,backup=None,memory=4096):
 log=(VM/'console.log').open('ab')
 args=[str(TOOLS/'usr/bin/qemu-system-x86_64'),'-enable-kvm','-cpu','host','-smp','4','-m',str(memory),'-display','none','-vga','none','-nodefaults','-no-reboot','-L',str(TOOLS/'usr/share/qemu'),'-bios',str(TOOLS/'usr/share/seabios/bios-256k.bin'),'-drive',f'file={disk},format=qcow2,if=virtio,cache=writeback,discard=unmap','-drive',f'file={VM/"seed.iso"},format=raw,media=cdrom,if=ide,readonly=on','-serial','stdio','-monitor','none','-netdev',f'user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:{PORT}-:22,hostfwd=tcp:127.0.0.1:28080-:8080,hostfwd=tcp:127.0.0.1:28090-:8090,hostfwd=tcp:127.0.0.1:28310-:8310,hostfwd=tcp:127.0.0.1:28470-:8470','-device','virtio-net-pci,netdev=net0,romfile=','-virtfs',f'local,path={ROOT/"prerequis-offline"},mount_tag=kit,security_model=none,readonly=on']
 if backup:args+=['-virtfs',f'local,path={backup},mount_tag=backup,security_model=none,readonly=on']
 p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,env=ENV,start_new_session=True)
 (VM/'process.json').write_text(json.dumps({'pid':p.pid,'disk':str(disk),'internet_blocked':True,'args':args},indent=2));return p.pid
def ready():
 for i in range(60):
  p=ssh('true',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  if p.returncode==0:return
  time.sleep(2)
 raise RuntimeError('La VM ne répond pas en SSH ; consulter console.log')
def shutdown():
 info=json.loads((VM/'process.json').read_text());ssh('sudo poweroff',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 for i in range(60):
  path=pathlib.Path('/proc')/str(info['pid'])/'stat'
  if not path.exists() or path.read_text().split()[2]=='Z':return
  time.sleep(1)
 raise RuntimeError('La VM ne s’est pas arrêtée')
if __name__=='__main__':
 initialize();print('PID',boot(VM/'baseline.qcow2'),flush=True)
