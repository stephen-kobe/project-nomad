import hashlib,pathlib,json,subprocess,datetime
r=pathlib.Path(__file__).resolve().parent;p=r/'prerequis-offline'
files=sorted((p/'debs').glob('*.deb'));records=[]
for f in files:
 value=subprocess.check_output(['dpkg-deb','--show','--showformat=${Package}\t${Version}\t${Architecture}',str(f)],text=True).split('\t')
 assert value[2] in ['amd64','all']
 records.append(dict(package=value[0],version=value[1],architecture=value[2],filename=f.name,size_bytes=f.stat().st_size))
(p/'PAQUETS.json').write_text(json.dumps({'ubuntu':'26.04','architecture':'amd64','source':'Dépôts Ubuntu signés resolute, resolute-updates et resolute-security','resolver':'APT avec état des paquets installé vide ; recommandations désactivées ; apparmor explicitement inclus','packages':records,'total_bytes':sum(x['size_bytes'] for x in records)},ensure_ascii=False,indent=2))
(p/'README.txt').write_text('LOT DE RESTAURATION NOMAD HORS LIGNE\nUbuntu 26.04 amd64 uniquement. Docker fourni par Ubuntu : docker.io, docker-compose-v2, containerd et runc.\nSur Ubuntu installé, dans la machine de remplacement, sans Internet :\nsudo bash /CHEMIN/prerequis-offline/installer-hors-ligne.sh\nLe lot est autonome ; aucune consultation de dépôt en ligne n’est effectuée.\nLes signatures des dépôts ont été contrôlées par APT lors de la collecte. Les fichiers sont couverts par SHA256SUMS.\nLa présence du rapport TEST-HORS-LIGNE.json avec state=complete atteste le test décrit dans ce rapport.\n')
entries=[x for x in p.rglob('*') if x.is_file() and x.name not in ['SHA256SUMS','lock'] and 'partial' not in x.parts]
with (p/'SHA256SUMS').open('w') as stream:
 for f in sorted(entries):
  h=hashlib.sha256(f.read_bytes()).hexdigest();stream.write(h+'  '+str(f.relative_to(p))+'\n')
print(len(files),'paquets',sum(x['size_bytes'] for x in records),'octets')
