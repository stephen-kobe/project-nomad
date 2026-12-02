#!/usr/bin/env python3
"""Publier la révision documentaire sans modifier les archives ou le rapport initial."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

ROOT=Path('/var/backups/nomad/nomad-20261201-175020')
SOURCE=Path(__file__).with_name('RESTAURATION.md')
STATUS=Path('/var/tmp/nomad-offline-document-status.json')
def digest(data):return hashlib.sha256(data).hexdigest()
def atomic(path,data,mode=0o600):
    fd,name=tempfile.mkstemp(prefix='.document-',dir=path.parent)
    with os.fdopen(fd,'wb') as stream:stream.write(data)
    os.chmod(name,mode);os.replace(name,path)
def main():
    if os.geteuid()!=0:raise PermissionError('Exécuter avec sudo dans un terminal indépendant.')
    os.umask(0o077)
    target=ROOT/'RESTAURATION.md';sums=ROOT/'SHA256SUMS-RESTAURATION'
    expected={}
    for line in sums.read_text().splitlines():
        value,name=line.split('  ',1)
        if Path(name).name!=name:raise ValueError('Chemin inattendu dans les empreintes.')
        expected[name]=value
        if digest((ROOT/name).read_bytes())!=value:raise ValueError('Fichier modifié : '+name)
    data=SOURCE.read_bytes()
    if data==target.read_bytes():
        atomic(STATUS,json.dumps({'state':'complete','already_updated':True,'document':str(target),'sha256':digest(data)},indent=2).encode(),0o644);return
    stamp=time.strftime('%Y%m%d-%H%M%S')
    previous='RESTAURATION.avant-hors-ligne-'+stamp+'.md'
    old=target.read_bytes();old_sums=sums.read_bytes()
    revision='REVISION-HORS-LIGNE-'+stamp+'.json'
    (ROOT/previous).write_bytes(old)
    info={'updated_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'document':'RESTAURATION.md','sha256':digest(data),'previous_document':previous,'previous_sha256':digest(old),'scope':'Ubuntu déjà installé ; installation locale des prérequis puis restauration sans Internet','offline_prerequisites_kit_present':False,'offline_prerequisites_installation_tested':False,'previous_simulation_report_unchanged':True,'restoration_command_tests_passed':True}
    (ROOT/revision).write_text(json.dumps(info,ensure_ascii=False,indent=2))
    try:
        atomic(target,data)
        expected.update({'RESTAURATION.md':digest(data),previous:digest(old),revision:digest((ROOT/revision).read_bytes())})
        atomic(sums,''.join(f'{value}  {name}\n' for name,value in expected.items()).encode())
        for name,value in expected.items():
            if digest((ROOT/name).read_bytes())!=value:raise ValueError('Contrôle final incorrect : '+name)
    except BaseException:
        atomic(target,old);atomic(sums,old_sums);raise
    atomic(STATUS,json.dumps({'state':'complete','document':str(target),'sha256':digest(data),'previous_document':previous,'checksums_verified':True,'backup_archives_unchanged':True,'offline_prerequisites_kit_present':False},ensure_ascii=False,indent=2).encode(),0o644)
    print('Document hors ligne ajouté, ancienne version conservée et empreintes vérifiées.')
if __name__=='__main__':main()
