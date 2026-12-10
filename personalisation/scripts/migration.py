#!/usr/bin/env python3
"""Exporter/restaurer une installation NOMAD privée, y compris les images Docker.
Aucun fichier produit par cet outil ne doit être envoyé sur GitHub.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import subprocess
import tarfile
import time
import urllib.parse
import urllib.request

MYSQL_RUNTIME_SOCKET = PurePosixPath('mysql/mysql.sock')
MYSQL_SOCKET_EXCLUDES = ('--exclude=./mysql/mysql.sock', '--exclude=mysql/mysql.sock')


def run(*args, capture=False):
    return subprocess.check_output(args, text=True) if capture else subprocess.run(args, check=True)


def docker_json(*args):
    return json.loads(run('docker', *args, capture=True))


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def private_json(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')


def is_nomad(container):
    return container['Name'].lstrip('/').startswith('nomad_') or (container['Config'].get('Labels') or {}).get('com.docker.compose.project') == 'project-nomad'


def validate_members(archive):
    """Refuse les chemins sortants, liens sortants et fichiers spéciaux avant extraction root."""
    with tarfile.open(archive, 'r:') as tar:
        for item in tar:
            path = PurePosixPath(item.name)
            if path.is_absolute() or '..' in path.parts:
                raise ValueError('Chemin interdit dans la sauvegarde : ' + item.name)
            # Ce lien est recréé par MySQL et exclu de toute extraction.
            if path == MYSQL_RUNTIME_SOCKET:
                continue
            if MYSQL_RUNTIME_SOCKET in path.parents:
                raise ValueError('Chemin dans le socket MySQL interdit : ' + item.name)
            if item.isdev() or item.isfifo():
                raise ValueError('Fichier spécial interdit : ' + item.name)
            if item.issym() or item.islnk():
                link = PurePosixPath(item.linkname)
                if link.is_absolute():
                    raise ValueError('Lien absolu interdit : ' + item.name)
                # Ne jamais autoriser de remontée : les volumes NOMAD n’en ont pas besoin.
                if '..' in link.parts:
                    raise ValueError('Lien sortant interdit : ' + item.name)


def relocate(value, source, destination):
    if isinstance(value, str):
        return value.replace(source + '/', destination + '/') if value != source else destination
    if isinstance(value, list):
        return [relocate(x, source, destination) for x in value]
    if isinstance(value, dict):
        return {k: relocate(v, source, destination) for k, v in value.items()}
    return value


def ensure_map_readiness(root):
    """Activer les couches du fork après une ancienne installation par JS monté."""
    maps = root / 'storage/maps/france-topo'
    profile = maps / 'profile.json'
    if profile.exists():
        return False
    installed = maps / 'detail/installed.json'
    if not installed.is_file() or not (maps / 'topo.js').is_file() or not (maps / 'dem').is_dir():
        return False
    metadata = json.loads(installed.read_text())
    archive = maps / 'detail/france-detail.bin'
    if not archive.is_file() or archive.stat().st_size != metadata['archive']['size_bytes']:
        raise ValueError('Impossible d’activer des cartes détaillées incomplètes.')
    private_json(profile, {'ready': True, 'source': 'profil-francais'})
    os.chmod(profile, 0o644)
    return True


def export_installation(root, bundle):
    if bundle.exists():
        raise ValueError('La destination existe déjà. Choisissez un dossier vide nouveau.')
    if bundle == root or root in bundle.parents:
        raise ValueError('La sauvegarde doit être stockée hors de l’installation, idéalement sur disque externe.')
    ids = run('docker', 'ps', '-aq', capture=True).split()
    containers = [c for c in docker_json('inspect', *ids) if is_nomad(c)] if ids else []
    if not any(c['Name'] == '/nomad_admin' for c in containers):
        raise ValueError('Installation NOMAD active introuvable.')
    # Tous les volumes doivent être inclus, sinon l’export ne serait pas autonome.
    # Le volume de communication de mise à jour est éphémère.
    for c in containers:
        for mount in c.get('Mounts', []):
            if mount['Type'] == 'bind' and mount['Source'] != '/var/run/docker.sock':
                p = Path(mount['Source']).resolve()
                if p != root and root not in p.parents and mount['Source'] not in ['/', '/dev', '/sys', '/proc']:
                    raise ValueError('Volume hors installation non inclus : ' + str(p))
            if mount['Type'] == 'volume' and mount.get('Name') != 'project-nomad_nomad-update-shared':
                raise ValueError('Volume nommé non pris en charge : ' + mount.get('Name', '?'))
    images = {c['Image']: 'nomad-fr-migration:' + c['Image'].split(':')[-1][:16] for c in containers}
    size = sum(p.stat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink())
    image_size = sum(docker_json('image', 'inspect', image)[0]['Size'] for image in images)
    bundle.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(bundle.parent).free < (size + image_size) * 1.1:
        raise ValueError('Espace insuffisant : prévoir au moins %.1f Gio sur la destination.' % ((size + image_size) * 1.1 / 2**30))
    bundle.mkdir(mode=0o700)
    compose = json.loads(run('docker', 'compose', '--project-directory', str(root), 'config', '--format', 'json', capture=True))
    by_name = {c['Name'].lstrip('/'): c for c in containers}
    for service in compose['services'].values():
        c = by_name.get(service.get('container_name', ''))
        if c:
            service['image'] = images[c['Image']]
            service['pull_policy'] = 'never'
            service.pop('build', None)
    for image, tag in images.items():
        run('docker', 'tag', image, tag)
    print('Export des images Docker ; les applications restent disponibles.', flush=True)
    run('docker', 'save', '-o', str(bundle / 'images.tar'), *images.values())
    os.chmod(bundle / 'images.tar', 0o600)
    running = [c['Id'] for c in containers if c['State']['Running']]
    try:
        print('Arrêt temporaire des applications pour une copie cohérente des bases de données.', flush=True)
        if running:
            run('docker', 'stop', '--time', '60', *running)
        run('tar', *MYSQL_SOCKET_EXCLUDES, '--numeric-owner', '--acls', '--xattrs', '-cpf', str(bundle / 'donnees.tar'), '-C', str(root), '.')
        os.chmod(bundle / 'donnees.tar', 0o600)
    finally:
        # Redémarrer aussi en cas d’échec ou d’interruption de la copie.
        if running:
            core = [c['Id'] for c in containers if c['Id'] in running and c['Name'] in ['/nomad_mysql', '/nomad_redis']]
            others = [x for x in running if x not in core]
            if core:
                run('docker', 'start', *core)
            if others:
                run('docker', 'start', *others)
    metadata = {'format': 1, 'created_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'architecture': platform.machine(), 'source_root': str(root), 'compose': compose, 'containers': containers, 'image_tags': images, 'checksums': {name: sha256(bundle / name) for name in ['images.tar', 'donnees.tar']}}
    private_json(bundle / 'manifest.json', metadata)
    print('Export privé prêt :', bundle)
    print('Ce dossier contient les comptes et secrets locaux. Ne le publiez pas.')


def wait_admin():
    for _ in range(180):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=5) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError('NOMAD ne répond pas ; consulter les journaux Docker.')


def rebase_shortcuts(old_host, new_host):
    if not old_host or not new_host:
        return
    base = 'http://127.0.0.1:8080/api/system/services'
    with urllib.request.urlopen(base, timeout=30) as response:
        services = json.load(response)
    if isinstance(services, dict):
        services = services.get('services', services.get('data', []))
    for service in services:
        original = service.get('custom_url')
        if not original:
            continue
        parsed = urllib.parse.urlsplit(original)
        if parsed.hostname != old_host:
            continue
        netloc = new_host + (':' + str(parsed.port) if parsed.port else '')
        value = urllib.parse.urlunsplit(parsed._replace(netloc=netloc))
        payload = json.dumps({'service_name': service['service_name'], 'custom_url': value}).encode()
        request = urllib.request.Request(base + '/custom-url', data=payload, method='PUT', headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=30) as response:
            if not json.load(response).get('success'):
                raise RuntimeError('Correction du raccourci refusée.')


def restore_installation(root, bundle, old_host, new_host):
    metadata = json.loads((bundle / 'manifest.json').read_text())
    if metadata.get('format') != 1:
        raise ValueError('Format de sauvegarde inconnu.')
    if metadata['architecture'] != platform.machine():
        raise ValueError('Les images de cette migration exigent la même architecture processeur. Utilisez l’installation neuve pour changer d’architecture.')
    if root.exists() and any(root.iterdir()):
        raise ValueError('La restauration exige un dossier de destination vide pour préserver toute installation existante.')
    names = set(run('docker', 'ps', '-a', '--format', '{{.Names}}', capture=True).split())
    if any(c['Name'].lstrip('/') in names for c in metadata['containers']):
        raise ValueError('Des conteneurs NOMAD existent déjà ; aucune modification effectuée.')
    for filename, expected in metadata['checksums'].items():
        if filename not in ['images.tar', 'donnees.tar'] or sha256(bundle / filename) != expected:
            raise ValueError('Sauvegarde incomplète ou empreinte invalide : ' + filename)
    validate_members(bundle / 'donnees.tar')
    root.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(bundle / 'donnees.tar') as tar:
        required = sum(x.size for x in tar if x.isfile())
    if shutil.disk_usage(root.parent).free < required * 1.1:
        raise ValueError('Espace disque insuffisant pour les données restaurées.')
    run('docker', 'load', '-i', str(bundle / 'images.tar'))
    root.mkdir(exist_ok=True)
    run('tar', *MYSQL_SOCKET_EXCLUDES, '--numeric-owner', '--acls', '--xattrs', '-xpf', str(bundle / 'donnees.tar'), '-C', str(root))
    ensure_map_readiness(root)
    source = metadata['source_root']
    compose = relocate(metadata['compose'], source, str(root))
    # Le compose résolu contient déjà les montages de l’ancien override.
    if (root / 'compose.override.yml').exists():
        (root / 'compose.override.yml').rename(root / 'compose.override.snapshot-prive')
    if (root / 'compose.yml').exists():
        (root / 'compose.yml').rename(root / 'compose.snapshot-prive')
    private_json(root / 'compose.yml', compose)
    run('docker', 'compose', '--project-directory', str(root), 'up', '-d', '--pull', 'never')
    core_names = {s.get('container_name') for s in compose['services'].values()}
    # Recréer les applications gérées par NOMAD avec leurs paramètres exacts.
    from http.client import HTTPConnection
    import socket
    class UnixConnection(HTTPConnection):
        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.connect('/var/run/docker.sock')
    api_version = run('docker', 'version', '--format', '{{.Server.APIVersion}}', capture=True).strip()
    for container in metadata['containers']:
        name = container['Name'].lstrip('/')
        if name in core_names:
            continue
        config = relocate(container['Config'], source, str(root))
        config.pop('Hostname', None)
        config['Image'] = metadata['image_tags'][container['Image']]
        host_config = relocate(container['HostConfig'], source, str(root))
        # Ces champs sont des résultats d’inspection, pas des paramètres de création.
        for key in ['ConsoleSize', 'ReadonlyPaths', 'MaskedPaths']:
            host_config.pop(key, None)
        config['HostConfig'] = host_config
        connection = UnixConnection('localhost')
        connection.request('POST', '/v' + api_version + '/containers/create?name=' + urllib.parse.quote(name), body=json.dumps(config), headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        body = response.read()
        if response.status != 201:
            raise RuntimeError('Création du conteneur refusée : ' + name + ' (HTTP ' + str(response.status) + ')')
        if container['State']['Running']:
            run('docker', 'start', json.loads(body)['Id'])
    wait_admin()
    rebase_shortcuts(old_host, new_host)
    print('Installation restaurée. Comptes, données et contenus conservés.')
    print('Adresse : http://' + (new_host or 'localhost') + ':8080')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['exporter', 'restaurer'])
    parser.add_argument('dossier', type=Path, help='Dossier privé sur un disque externe')
    parser.add_argument('--installation', type=Path, default=Path('/opt/project-nomad'))
    parser.add_argument('--ancien-hote', help='Ancienne IP ou ancien nom DNS, pour corriger les raccourcis locaux')
    parser.add_argument('--nouvel-hote', help='Nouvelle IP ou nouveau nom DNS')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Exécutez cette commande dans votre terminal avec sudo.')
    if not shutil.which('docker'):
        parser.error('Docker et Docker Compose v2 doivent être installés.')
    os.umask(0o077)
    root = args.installation.resolve()
    bundle = args.dossier.resolve()
    if args.action == 'exporter':
        export_installation(root, bundle)
    else:
        restore_installation(root, bundle, args.ancien_hote, args.nouvel_hote)


if __name__ == '__main__':
    main()
