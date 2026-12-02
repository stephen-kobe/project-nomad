#!/usr/bin/env python3
"""Transfert privé de NOMAD, à lancer dans un terminal administrateur local."""
import argparse
import fcntl
import getpass
import importlib.util
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import time
import urllib.request

BASE = Path(__file__).resolve().parent
HELPER = BASE.parent / 'scripts/migration.py'
ROOT = Path('/opt/project-nomad')
SOURCE = '192.168.1.228'
DESTINATION = '192.168.1.104'
STATUS = Path('/var/tmp/nomad-migration-status.json')
SSH = [
    'ssh', '-F', '/dev/null', '-i', '/home/nomad/.ssh/nomad-migration',
    '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
    '-o', 'ConnectTimeout=15', '-o', 'ServerAliveInterval=30',
    '-o', 'ServerAliveCountMax=6', '-o', 'StrictHostKeyChecking=yes',
    '-o', 'UserKnownHostsFile=/home/nomad/.ssh/known_hosts',
    'nomad@' + SOURCE,
]


def status(stage, **details):
    data = {'stage': stage, 'updated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **details}
    temporary = STATUS.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False))
    temporary.chmod(0o644)
    temporary.replace(STATUS)
    print(stage, flush=True)


def run(*arguments):
    subprocess.run(arguments, check=True)


class Source:
    def __init__(self, password):
        self.password = password

    def command(self, *arguments):
        return SSH + [shlex.join(['sudo', '-S', '-p', '', '--', *arguments])]

    def capture(self, *arguments):
        result = subprocess.run(
            self.command(*arguments), input=(self.password + '\n').encode(),
            stdout=subprocess.PIPE, check=True,
        )
        return result.stdout

    def python(self, code):
        return json.loads(self.capture('python3', '-c', code))

    def stream(self, path, *arguments):
        partial = path.with_suffix(path.suffix + '.part')
        if partial.exists():
            partial.rename(partial.with_name(partial.name + '.interrompu-' + time.strftime('%Y%m%d-%H%M%S')))
        with partial.open('xb') as output:
            process = subprocess.Popen(self.command(*arguments), stdin=subprocess.PIPE, stdout=output)
            try:
                process.communicate((self.password + '\n').encode())
            except BaseException:
                process.terminate()
                process.wait()
                raise
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, arguments)
        partial.replace(path)


INVENTORY_CODE = '''
import json, pathlib, sqlite3
root = pathlib.Path('/opt/project-nomad')
databases = [root / 'storage/kolibri-gen2/db.sqlite3']
databases += list((root / 'storage/homebox').rglob('*.db'))
databases += list((root / 'storage/homebox').rglob('*.sqlite'))
databases += list((root / 'storage/homebox').rglob('*.sqlite3'))
counts = {}
selected = {'users', 'items', 'locations', 'groups', 'labels', 'attachments',
            'kolibriauth_facilityuser', 'kolibriauth_facility'}
for path in databases:
    if not path.is_file():
        continue
    connection = sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True)
    for (table,) in connection.execute("select name from sqlite_master where type='table'"):
        if table.lower() in selected:
            counts[str(path.relative_to(root)) + ':' + table] = connection.execute(
                'select count(*) from "' + table.replace('"', '""') + '"').fetchone()[0]
    connection.close()
maps = root / 'storage/maps'
map_files = [p for p in maps.rglob('*') if p.is_file()]
inventory = {
    'database_counts': counts,
    'zim_files': sorted((p.name, p.stat().st_size) for p in (root / 'storage/zim').glob('*.zim')),
    'map_files': len(map_files),
    'map_bytes': sum(p.stat().st_size for p in map_files),
}
print(json.dumps(inventory))
'''


def load_helper():
    spec = importlib.util.spec_from_file_location('nomad_migration', HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metadata_code():
    return '''
import json, pathlib, platform, subprocess
namespace = {'__name__': 'nomad_migration_helpers'}
exec(HELPER_SOURCE, namespace)
root = pathlib.Path('/opt/project-nomad')
docker_json = namespace['docker_json']
ids = namespace['run']('docker', 'ps', '-aq', capture=True).split()
containers = [c for c in docker_json('inspect', *ids) if namespace['is_nomad'](c)] if ids else []
if not any(c['Name'] == '/nomad_admin' for c in containers):
    raise RuntimeError('Installation source NOMAD introuvable')
for container in containers:
    for mount in container.get('Mounts', []):
        if mount['Type'] == 'bind' and mount['Source'] not in ['/var/run/docker.sock', '/', '/dev', '/sys', '/proc']:
            path = pathlib.Path(mount['Source']).resolve()
            if path != root and root not in path.parents:
                raise RuntimeError('Volume externe exigeant une copie spécifique : ' + str(path))
        if mount['Type'] == 'volume' and mount.get('Name') != 'project-nomad_nomad-update-shared':
            raise RuntimeError('Volume nommé exigeant une copie spécifique : ' + mount.get('Name', '?'))
images = {c['Image']: 'nomad-fr-migration:' + c['Image'].split(':')[-1][:16] for c in containers}
compose = json.loads(namespace['run']('docker', 'compose', '--project-directory', str(root), 'config', '--format', 'json', capture=True))
by_name = {c['Name'].lstrip('/'): c for c in containers}
for service in compose['services'].values():
    container = by_name.get(service.get('container_name', ''))
    if container:
        service['image'] = images[container['Image']]
        service['pull_policy'] = 'never'
        service.pop('build', None)
size = sum(p.stat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink())
image_size = sum(docker_json('image', 'inspect', image)[0]['Size'] for image in images)
print(json.dumps({'format': 1, 'architecture': platform.machine(), 'source_root': str(root),
                  'compose': compose, 'containers': containers, 'image_tags': images,
                  'estimated_data_bytes': size, 'estimated_image_bytes': image_size}))
'''.replace('HELPER_SOURCE', repr(HELPER.read_text()))


def restart_source(source, running):
    core = [c['Id'] for c in running if c['Name'] in ['/nomad_mysql', '/nomad_redis']]
    others = [c['Id'] for c in running if c['Id'] not in core]
    if core:
        source.capture('docker', 'start', *core)
    if others:
        source.capture('docker', 'start', *others)


def remove_containers(helper):
    ids = helper.run('docker', 'ps', '-aq', capture=True).split()
    containers = [c for c in helper.docker_json('inspect', *ids) if helper.is_nomad(c)] if ids else []
    if containers:
        run('docker', 'stop', '--time', '60', *(c['Id'] for c in containers))
        run('docker', 'rm', *(c['Id'] for c in containers))


def verify(expected):
    actual = json.loads(subprocess.check_output([sys.executable, '-c', INVENTORY_CODE], text=True))
    if actual != expected:
        raise RuntimeError('Inventaire restauré différent de la source. Consulter les inventaires privés.')
    with urllib.request.urlopen('http://' + DESTINATION + ':8080/api/system/services', timeout=30) as response:
        services = json.load(response)
    for service in services:
        if service.get('is_link_tile') or not service.get('installed'):
            continue
        port = str(service.get('ui_location', ''))
        if port.isdigit():
            for attempt in range(60):
                try:
                    with urllib.request.urlopen('http://' + DESTINATION + ':' + port, timeout=10) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                if attempt == 59:
                    raise RuntimeError('Interface inaccessible : ' + service['service_name'])
                time.sleep(3)
    return actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    global SOURCE, DESTINATION, SSH
    parser.add_argument('--source', required=True, help='Adresse de l’ancienne machine')
    parser.add_argument('--destination', required=True, help='Adresse de la machine de destination')
    parser.add_argument('--utilisateur-ssh', default='nomad')
    parser.add_argument('--cle-ssh', type=Path, default=Path.home()/'.ssh/nomad-migration')
    parser.add_argument('--known-hosts', type=Path, default=Path.home()/'.ssh/known_hosts')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--authenticate', action='store_true', help='Demander le mot de passe local sans délai d’expiration')
    parser.add_argument('--resume', type=Path, help='Réutiliser une sauvegarde locale terminée avant la bascule')
    args = parser.parse_args()
    SOURCE, DESTINATION = args.source, args.destination
    SSH = ['ssh', '-F', '/dev/null', '-i', str(args.cle_ssh), '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=6', '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=\"'+str(args.known_hosts)+'\"', args.utilisateur_ssh+'@'+SOURCE]
    if args.plan:
        print('Source : nomad@' + SOURCE + ' ; destination : ' + DESTINATION)
        print('Sauvegarde privée locale, transfert direct des images et données, restauration et vérification.')
        print('Les applications source seront arrêtées pendant la copie des bases et données, puis redémarrées.')
        print('La nouvelle installation sera remplacée par la source après sauvegarde. Retour arrière automatique en cas d’échec de restauration.')
        return
    if args.authenticate and os.geteuid() != 0:
        password = getpass.getpass('Mot de passe administrateur de la nouvelle machine (saisie sans limite de temps) : ')
        command = ['sudo', '-S', '-p', '', '--', sys.executable, str(Path(__file__).resolve()), '--source', SOURCE, '--destination', DESTINATION, '--utilisateur-ssh', args.utilisateur_ssh, '--cle-ssh', str(args.cle_ssh), '--known-hosts', str(args.known_hosts)]
        if args.resume:
            command += ['--resume', str(args.resume)]
        result = subprocess.run(
            command,
            input=(password + '\n').encode(),
        )
        raise SystemExit(result.returncode)
    if os.geteuid() != 0:
        parser.error('Lancer ce script avec sudo dans le terminal de la nouvelle machine.')
    os.umask(0o077)
    lock = open('/run/lock/nomad-migration.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise RuntimeError('Une migration est déjà en cours.')
    helper = load_helper()
    run('docker', 'info', '--format', '{{.ServerVersion}}')
    password = getpass.getpass('Mot de passe sudo de nomad sur ' + SOURCE + ' : ')
    source = Source(password)
    source.capture('true')
    metadata = source.python(metadata_code())
    if metadata['architecture'] != platform.machine():
        raise RuntimeError('Architectures différentes : restauration des images impossible.')
    required = (metadata['estimated_data_bytes'] + metadata['estimated_image_bytes']) * 2.2
    required += sum(p.stat().st_size for p in ROOT.rglob('*') if p.is_file() and not p.is_symlink()) * 2.2
    if shutil.disk_usage(ROOT.parent).free < required:
        raise RuntimeError('Espace libre insuffisant pour la copie, la sauvegarde et le retour arrière.')
    if args.resume:
        workspace = args.resume.resolve()
        if workspace.parent != Path('/opt/nomad-migrations'):
            raise RuntimeError('Le dossier de reprise doit être dans /opt/nomad-migrations.')
        if (workspace / 'installation-neuve-originale').exists():
            raise RuntimeError('La bascule a déjà commencé. Examiner la restauration avant toute reprise.')
        bundle = workspace / 'source'
        if any((bundle / name).exists() for name in ['manifest.json', 'donnees.tar', 'inventory.json']):
            raise RuntimeError('La copie des données a déjà commencé. Examiner cette sauvegarde avant la reprise.')
        backup = workspace / 'installation-neuve'
        backup_metadata = json.loads((backup / 'manifest.json').read_text())
        status('Vérification de la sauvegarde locale conservée après redémarrage', workspace=str(workspace))
        for name in ['images.tar', 'donnees.tar']:
            if helper.sha256(backup / name) != backup_metadata['checksums'][name]:
                raise RuntimeError('Sauvegarde locale incomplète : ' + name)
        helper.validate_members(backup / 'donnees.tar')
        if (bundle / 'images.tar').exists():
            (bundle / 'images.tar').rename(bundle / ('images.tar.interrompu-' + time.strftime('%Y%m%d-%H%M%S')))
    else:
        stamp = time.strftime('%Y%m%d-%H%M%S')
        workspace = Path('/opt/nomad-migrations') / stamp
        workspace.mkdir(parents=True, mode=0o700)
        bundle = workspace / 'source'
        bundle.mkdir(mode=0o700)
        status('Sauvegarde de l’installation actuelle', workspace=str(workspace))
        backup = workspace / 'installation-neuve'
        helper.export_installation(ROOT, backup)
    status('Transfert des images Docker de l’ancienne machine', workspace=str(workspace))
    for image, tag in metadata['image_tags'].items():
        source.capture('docker', 'tag', image, tag)
    source.stream(bundle / 'images.tar', 'docker', 'save', *metadata['image_tags'].values())
    running = [c for c in metadata['containers'] if c['State']['Running']]
    status('Copie cohérente des données ; applications source temporairement arrêtées', workspace=str(workspace))
    try:
        if running:
            source.capture('docker', 'stop', '--time', '60', *(c['Id'] for c in running))
        expected = source.python(INVENTORY_CODE)
        helper.private_json(bundle / 'inventory.json', expected)
        source.stream(bundle / 'donnees.tar', 'tar', *helper.MYSQL_SOCKET_EXCLUDES, '--numeric-owner', '--acls', '--xattrs', '-cpf', '-', '-C', str(ROOT), '.')
    finally:
        restart_source(source, running)
    metadata['checksums'] = {name: helper.sha256(bundle / name) for name in ['images.tar', 'donnees.tar']}
    metadata['created_at'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    admin_environment = metadata['compose']['services']['admin'].setdefault('environment', {})
    admin_environment['URL'] = 'http://' + DESTINATION + ':8080'
    helper.private_json(bundle / 'manifest.json', metadata)
    status('Validation de la sauvegarde source', workspace=str(workspace))
    helper.validate_members(bundle / 'donnees.tar')
    original = workspace / 'installation-neuve-originale'
    try:
        status('Restauration complète sur la nouvelle machine', workspace=str(workspace))
        remove_containers(helper)
        ROOT.rename(original)
        helper.restore_installation(ROOT, bundle, SOURCE, DESTINATION)
        status('Vérification des applications, des archives, des cartes et des bases', workspace=str(workspace))
        actual = verify(expected)
    except BaseException:
        # La sauvegarde complète permet de recréer aussi les conteneurs gérés par NOMAD.
        status('Retour à l’installation précédente', workspace=str(workspace))
        remove_containers(helper)
        if ROOT.exists():
            ROOT.rename(workspace / 'restauration-interrompue')
        helper.restore_installation(ROOT, backup, DESTINATION, DESTINATION)
        raise
    status('Migration terminée et vérifiée', workspace=str(workspace), inventory=actual)
    print('NOMAD : http://' + DESTINATION + ':8080', flush=True)
    print('Sauvegardes privées conservées dans ' + str(workspace), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        status('Migration interrompue', error=str(error))
        raise
