#!/usr/bin/env python3
"""Exécuter la procédure de restauration avec extraction réelle et Docker simulé."""
import argparse
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shlex
import signal
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from unittest.mock import patch

STATUS = Path('/var/tmp/nomad-restore-simulation-status.json')


def atomic_json(path, data, public=False):
    fd, name = tempfile.mkstemp(prefix='.simulation-', dir=path.parent)
    with os.fdopen(fd, 'w') as stream: json.dump(data, stream, ensure_ascii=False, indent=2)
    os.chmod(name, 0o644 if public else 0o600)
    os.replace(name, path)


def status(stage, **details):
    atomic_json(STATUS, {'stage':stage, 'updated_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'), **details}, public=True)
    print(stage, flush=True)


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(8*1024*1024),b''): h.update(block)
    return h.hexdigest()


def load_helper(bundle):
    spec=importlib.util.spec_from_file_location('backup_restore_under_test',bundle/'migration.py')
    helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
    return helper


def command_from_document(document, bundle, destination, address):
    match=re.search(r'<!-- simulation:restauration -->\s*```bash\s*\n(.*?)\n```',document,re.S)
    if not match: raise ValueError('Commande principale absente du document.')
    values={'SAUVEGARDE':str(bundle),'INSTALLATION':str(destination),'NOUVELLE_IP':address}
    command=re.sub(r'\$([A-Z_]+)',lambda m:values[m[1]],match[1])
    args=shlex.split(command)
    expected=['sudo','python3',str(bundle/'migration.py'),'restaurer',str(bundle),'--ancien-hote','192.168.1.228','--nouvel-hote',address,'--installation',str(destination)]
    if args != expected: raise ValueError('La commande du document ne correspond pas au scénario de test.')
    return args[2:]


def execute_restore(helper, bundle, destination, document, checked, compose_check=True):
    """Seul GNU tar est exécuté ; toute opération Docker est interceptée."""
    calls=[];created=[];started=[];checks=[]
    metadata=json.loads((bundle/'manifest.json').read_text())
    real_hash=helper.sha256
    def cached_hash(path):
        path=Path(path);entry=checked.get(path.name)
        signature=(path.stat().st_ino,path.stat().st_size,path.stat().st_mtime_ns,path.stat().st_ctime_ns)
        if entry and entry[0]==signature:return entry[1]
        return real_hash(path)
    def run(*args,capture=False):
        calls.append(list(args))
        if args[:2]==('docker','ps'):return ''
        if args[:2]==('docker','load'):
            with tarfile.open(bundle/'images.tar','r:') as tar:
                manifest=json.load(tar.extractfile('manifest.json'))
                tags={tag for image in manifest for tag in image.get('RepoTags',[])}
                if not set(metadata['image_tags'].values()) <= tags:raise ValueError('Images sauvegardées manquantes.')
            return None
        if args[0]=='tar':
            if args[-1]!=str(destination) or args[args.index('-C')+1]!=str(destination):raise AssertionError('Extraction hors simulation.')
            status('Extraction réelle dans le dossier isolé')
            subprocess.run(args,check=True);return None
        if args[:2]==('docker','compose'):
            if args[2:5]!=('--project-directory',str(destination),'up'):raise AssertionError(args)
            if compose_check:
                value=subprocess.check_output(['docker','compose','--project-directory',str(destination),'config','--format','json'],stderr=subprocess.PIPE,text=True)
                parsed=json.loads(value)
                if set(parsed['services'])!=set(metadata['compose']['services']):raise ValueError('Services Compose différents.')
            return None
        if args[:2]==('docker','version'):return '1.47\n'
        if args[:2]==('docker','start'):
            started.extend(args[2:]);return None
        raise AssertionError('Commande non autorisée dans la simulation : '+repr(args[:2]))
    class Response:
        status=201
        def __init__(self,name):self.name=name
        def read(self):return json.dumps({'Id':'simulation-'+self.name}).encode()
    def request(connection,method,url,body=None,headers=None):
        if method!='POST' or not url.startswith('/v1.47/containers/create?name='):raise AssertionError('Appel Docker inattendu.')
        from urllib.parse import unquote
        connection._simulated_name=unquote(url.split('name=',1)[1])
        config=json.loads(body)
        if config['Image'] not in metadata['image_tags'].values():raise ValueError('Image recréée incorrecte.')
        created.append({'name':connection._simulated_name,'image':config['Image'],'host_config':config['HostConfig']})
    argv=command_from_document(document,bundle,destination,'192.168.1.229')
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(helper,'run',side_effect=run))
        stack.enter_context(patch.object(helper,'sha256',side_effect=cached_hash))
        stack.enter_context(patch.object(helper,'wait_admin',side_effect=lambda:checks.append('health_simulated')))
        stack.enter_context(patch.object(helper,'rebase_shortcuts',side_effect=lambda old,new:checks.append(['shortcuts_simulated',old,new])))
        stack.enter_context(patch('http.client.HTTPConnection.request',new=request))
        stack.enter_context(patch('http.client.HTTPConnection.getresponse',new=lambda con:Response(con._simulated_name)))
        stack.enter_context(patch('socket.socket',side_effect=AssertionError('Toute connexion réseau est interdite dans la simulation.')))
        stack.enter_context(patch.object(sys,'argv',argv))
        helper.main()
    config=json.loads((destination/'compose.yml').read_text())
    expected=helper.relocate(metadata['compose'],metadata['source_root'],str(destination))
    if config!=expected:raise ValueError('La configuration restaurée diffère de la relocation attendue.')
    core={s.get('container_name') for s in config['services'].values()}
    managed={c['Name'].lstrip('/') for c in metadata['containers'] if c['Name'].lstrip('/') not in core}
    if {c['name'] for c in created} != managed:raise ValueError('Applications gérées non recréées.')
    for c in created:
        serialized=json.dumps(c['host_config'])
        if metadata['source_root']+'/' in serialized:raise ValueError('Ancien chemin conservé dans les volumes.')
    return {'docker_actions_simulated':calls,'managed_containers_simulated':[c['name'] for c in created],'health_checks_simulated':checks,'compose_validated':compose_check}


def refusal_tests(helper,bundle,parent):
    target=parent/'existing';target.mkdir();sentinel=target/'keep';sentinel.write_text('keep')
    try:helper.restore_installation(target,bundle,None,None)
    except ValueError as error:
        if 'vide' not in str(error):raise
    else:raise AssertionError('Une destination non vide a été acceptée.')
    if sentinel.read_text()!='keep':raise AssertionError('L’existant a été modifié.')
    with patch.object(helper,'run',return_value='nomad_admin\n'):
        try:helper.restore_installation(parent/'empty',bundle,None,None)
        except ValueError as error:
            if 'conteneurs' not in str(error):raise
        else:raise AssertionError('Un conflit de conteneur a été accepté.')
    return ['destination_non_vide_refusee','conteneurs_existants_refuses']


def verify_extraction(helper,bundle,destination):
    expected=json.loads((bundle/'verification.json').read_text());count=0
    transformed={'compose.yml','compose.override.yml','compose.snapshot-prive','compose.override.snapshot-prive'}
    status('Comparaison des fichiers extraits et des cartes')
    with tarfile.open(bundle/'donnees.tar','r:') as tar:
        for member in tar:
            name=str(PurePosixPath(member.name))
            if name in transformed or PurePosixPath(name)==helper.MYSQL_RUNTIME_SOCKET:continue
            path=destination/name
            if member.isfile():
                if not path.is_file() or path.stat().st_size!=member.size:raise ValueError('Fichier extrait manquant ou de taille différente : '+name)
                count+=1
            elif member.issym():
                if not path.is_symlink() or os.readlink(path)!=member.linkname:raise ValueError('Lien restauré incorrect : '+name)
    maproot=destination/'storage/maps/france-topo'
    installed=json.loads((maproot/'detail/installed.json').read_text())
    if digest(maproot/'detail/france-detail.bin')!=installed['archive']['sha256']:raise ValueError('Carte nationale restaurée incorrecte.')
    for name,reference in installed['assets'].items():
        if digest(maproot/name)!=reference['sha256']:raise ValueError('Programme de carte incorrect : '+name)
    terrain=list((maproot/'dem').glob('*/*/*.webp'))
    if len(terrain)!=installed['total_terrain_tiles'] or sum(p.stat().st_size for p in terrain)!=installed['total_terrain_bytes']:raise ValueError('Relief restauré incomplet.')
    zims=list((destination/'storage/zim').glob('*.zim'))
    if len(zims)!=expected['zim_files']:raise ValueError('Contenus Kiwix incomplets.')
    status('Vérification des bases restaurées et des comptes')
    counts={}
    for name,reference in expected['database_tables'].items():
        with contextlib.closing(sqlite3.connect('file:'+str(destination/name)+'?mode=ro',uri=True)) as con:
            if con.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('Base restaurée incorrecte : '+name)
            tables={table:con.execute('SELECT count(*) FROM "'+table.replace('"','""')+'"').fetchone()[0] for table in reference}
            if tables!=reference:raise ValueError('Comptes ou inventaire différents de la sauvegarde : '+name)
            counts[name]=tables
    return {'regular_files_checked':count,'zim_files':len(zims),'terrain_tiles':len(terrain),'national_map_sha256_verified':True,'map_programs_verified':len(installed['assets']),'database_counts':counts}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sauvegarde',type=Path,required=True)
    parser.add_argument('--modele',type=Path)
    args=parser.parse_args()
    if os.geteuid()!=0:parser.error('Lancer avec sudo dans un terminal indépendant.')
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit('Simulation interrompue')))
    bundle=args.sauvegarde.resolve()
    lock=open('/run/lock/nomad-restore-simulation.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    report={'state':'running','started_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'backup':str(bundle),'real_docker_restore':False}
    try:
        metadata=json.loads((bundle/'manifest.json').read_text())
        if platform.machine()!=metadata['architecture']:raise ValueError('Architecture différente de la sauvegarde.')
        # Vérifier le manifeste des fichiers initiaux AVANT d’importer l’outil sauvegardé.
        checked={}
        for line in (bundle/'SHA256SUMS').read_text().splitlines():
            value,name=line.split('  ',1)
            if '/' in name or name.startswith('.') or len(value)!=64:raise ValueError('Liste d’empreintes inattendue.')
            path=bundle/name
            status('Vérification de l’empreinte : '+name)
            if digest(path)!=value:raise ValueError('Empreinte incorrecte : '+name)
            st=path.stat();checked[name]=((st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns),value)
        if not {'images.tar','donnees.tar','migration.py','manifest.json','verification.json'} <= set(checked):raise ValueError('Liste d’empreintes incomplète.')
        for name,value in metadata['checksums'].items():
            if name not in checked or checked[name][1]!=value:raise ValueError('Manifeste et empreintes incohérents.')
        status('Inventaire de l’archive et calcul de l’espace nécessaire')
        with tarfile.open(bundle/'donnees.tar','r:') as tar:required=sum(m.size for m in tar if m.isfile())
        if shutil.disk_usage('/var/tmp').free < required*1.1:raise ValueError('Espace insuffisant pour l’extraction isolée avec 10 % de marge.')
        sizes=sum((bundle/name).stat().st_size for name in ['images.tar','donnees.tar'])
        template=args.modele or bundle/'RESTAURATION.md'
        text=template.read_text()
        for key,value in {'ARCHITECTURE':metadata['architecture'],'CREATED_AT':metadata['created_at'],'SIZE_GB':f'{sizes/1e9:.2f}','SIZE_GIB':f'{sizes/2**30:.2f}','DATA_GIB':f'{required/2**30:.2f}'}.items():text=text.replace('{{'+key+'}}',value)
        if re.search(r'\{\{[A-Z_]+\}\}',text):raise ValueError('Document non finalisé.')
        (bundle/'RESTAURATION.md').write_text(text)
        if args.modele and args.modele.resolve() != (bundle/'RESTAURATION.md').resolve():
            args.modele.write_text(text)
        # Conserver une copie exacte de ce programme pour rendre le test reproductible.
        own=Path(__file__).resolve();copy=bundle/'simulation-restauration.py'
        if own!=copy:shutil.copyfile(own,copy)
        helper=load_helper(bundle)
        with tempfile.TemporaryDirectory(prefix='nomad-restore-simulation-',dir='/var/tmp') as temporary:
            parent=Path(temporary);destination=parent/'installation'
            status('Test des protections avant restauration')
            report['refusals']=refusal_tests(helper,bundle,parent)
            status('Exécution de la commande documentée avec Docker simulé')
            report.update(execute_restore(helper,bundle,destination,text,checked))
            report.update(verify_extraction(helper,bundle,destination))
            status('Nettoyage de l’extraction temporaire isolée')
        report.update(state='complete',finished_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'),backup_archive_bytes=sizes,temporary_extraction_removed=True)
        atomic_json(bundle/'RAPPORT-SIMULATION.json',report)
        files=['RESTAURATION.md','simulation-restauration.py','RAPPORT-SIMULATION.json']
        (bundle/'SHA256SUMS-RESTAURATION').write_text(''.join(f'{digest(bundle/name)}  {name}\n' for name in files))
        status('complete',backup=str(bundle),backup_archive_bytes=sizes,zim_files=report['zim_files'],terrain_tiles=report['terrain_tiles'],regular_files_checked=report['regular_files_checked'],real_docker_restore=False)
    except BaseException as error:
        report.update(state='failed',error=type(error).__name__+': '+str(error))
        if bundle.is_dir():atomic_json(bundle/'RAPPORT-SIMULATION.json',report)
        status('failed',error=type(error).__name__)
        raise


if __name__=='__main__':main()
