#!/usr/bin/env python3
"""Sauvegarde privée autonome de NOMAD, avec contrôles des contenus archivés."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import sqlite3
import tarfile
import tempfile
import time
import migration

STATUS = Path('/var/tmp/nomad-backup-status.json')


def status(stage, **details):
    fd, temporary = tempfile.mkstemp(prefix='.nomad-backup-', dir=STATUS.parent)
    with os.fdopen(fd, 'w') as stream:
        json.dump({'stage': stage, 'updated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **details}, stream, ensure_ascii=False)
    os.chmod(temporary, 0o644)
    os.replace(temporary, STATUS)
    print(stage, flush=True)


def verify_contents(bundle):
    metadata = json.loads((bundle / 'manifest.json').read_text())
    migration.validate_members(bundle / 'donnees.tar')
    summary = {'zim_files': 0, 'english_zim_files': 0, 'terrain_tiles': 0, 'map_bytes': 0, 'database_tables': {}}
    required = {'storage/maps/france-topo/detail/france-detail.bin',
                'storage/maps/france-topo/detail/installed.json',
                'storage/maps/france-topo/detail-profile.json',
                'storage/homebox/homebox.db', 'storage/kolibri-gen2/db.sqlite3', 'compose.yml'}
    found = set()
    mysql_files = 0
    archive_size = None
    installed = None
    with tarfile.open(bundle / 'donnees.tar', 'r:') as archive, tempfile.TemporaryDirectory(prefix='nomad-backup-check-') as temporary:
        databases = {}
        for member in archive:
            name = str(PurePosixPath(member.name))
            if name in required: found.add(name)
            if not member.isfile(): continue
            if name.startswith('mysql/'): mysql_files += 1
            if name.startswith('storage/zim/') and name.endswith('.zim'):
                summary['zim_files'] += 1
                if '_en_' in name or '/wikipedia_en_' in name: summary['english_zim_files'] += 1
            if name.startswith('storage/maps/'):
                summary['map_bytes'] += member.size
            if name.startswith('storage/maps/france-topo/dem/') and name.endswith('.webp'): summary['terrain_tiles'] += 1
            if name == 'storage/maps/france-topo/detail/france-detail.bin': archive_size = member.size
            if name == 'storage/maps/france-topo/detail/installed.json': installed = json.load(archive.extractfile(member))
            for database in ['storage/homebox/homebox.db', 'storage/kolibri-gen2/db.sqlite3']:
                if name in [database, database+'-wal', database+'-shm']:
                    destination = Path(temporary) / ('homebox' if 'homebox' in database else 'kolibri') / Path(name).name
                    destination.parent.mkdir(exist_ok=True)
                    with archive.extractfile(member) as source, destination.open('wb') as output: shutil.copyfileobj(source, output)
                    if name == database: databases[database] = destination
        if required - found: raise ValueError('Fichiers essentiels manquants : ' + ', '.join(sorted(required-found)))
        if not mysql_files: raise ValueError('Base MySQL absente de la sauvegarde.')
        if archive_size != installed['archive']['size_bytes'] or summary['terrain_tiles'] != installed['total_terrain_tiles']:
            raise ValueError('Cartes archivées incomplètes.')
        for name, path in databases.items():
            with contextlib.closing(sqlite3.connect(path)) as connection:
                if connection.execute('PRAGMA quick_check').fetchall() != [('ok',)]: raise ValueError('Base archivée incorrecte : '+name)
                counts = {}
                for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                    counts[table] = connection.execute('SELECT count(*) FROM "'+table.replace('"','""')+'"').fetchone()[0]
                summary['database_tables'][name] = counts
    summary['mysql_files'] = mysql_files
    summary['containers'] = [c['Name'].lstrip('/') for c in metadata['containers']]
    summary['archive_bytes'] = archive_size
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', type=Path, default=Path('/var/backups/nomad'))
    args = parser.parse_args()
    if os.geteuid() != 0: parser.error('Lancer avec sudo dans un terminal indépendant.')
    os.umask(0o077)
    lock = open('/run/lock/nomad-complete-backup.lock', 'w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit('Sauvegarde interrompue')))
    root = Path('/opt/project-nomad')
    bundle = args.destination.resolve() / ('nomad-' + time.strftime('%Y%m%d-%H%M%S'))
    original_run, original_hash = migration.run, migration.sha256
    def monitored_run(*arguments, capture=False):
        if arguments[:2] == ('docker','save'): status('Copie des images des applications', destination=str(bundle))
        elif arguments[:2] == ('docker','stop'): status('Arrêt temporaire des applications', destination=str(bundle))
        elif arguments[0] == 'tar': status('Copie cohérente des données et cartes', destination=str(bundle))
        elif arguments[:2] == ('docker','start'): status('Relance des applications', destination=str(bundle))
        return original_run(*arguments,capture=capture)
    def monitored_hash(path):
        status('Vérification intégrale : '+Path(path).name, destination=str(bundle))
        return original_hash(path)
    migration.run, migration.sha256 = monitored_run, monitored_hash
    try:
        status('Contrôle préalable et espace disponible', destination=str(bundle))
        migration.export_installation(root, bundle)
        status('Contrôle des cartes et bases archivées', destination=str(bundle))
        summary = verify_contents(bundle)
        migration.private_json(bundle / 'verification.json', summary)
        shutil.copyfile(Path(migration.__file__), bundle / 'migration.py')
        os.chmod(bundle / 'migration.py', 0o600)
        (bundle / 'restaurer.sh').write_text('''#!/bin/sh
set -eu
BACKUP_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sudo python3 "$BACKUP_DIR/migration.py" restaurer "$BACKUP_DIR" --ancien-hote 192.168.1.228 "$@"
''')
        (bundle / 'RESTAURATION.txt').write_text('''SAUVEGARDE PRIVÉE NOMAD

Ce dossier contient les comptes, les secrets, les contenus et les images des applications.
Copier le dossier complet sur un autre disque pour se protéger d’une panne du disque actuel.

RESTAURATION SUR UNE MACHINE DE REMPLACEMENT
1. Installer Linux, Docker Engine, Docker Compose v2 et Python 3.10 ou plus.
   Utiliser la même architecture processeur que celle indiquée dans manifest.json.
2. Copier ce dossier complet. Prévoir les ports de Nomad et assez d’espace disque.
3. Vérifier les fichiers : sudo sh -c 'cd "/CHEMIN/SAUVEGARDE" && sha256sum -c SHA256SUMS'
4. Sur une installation vide, lancer :
   sudo bash "/CHEMIN/SAUVEGARDE/restaurer.sh" --nouvel-hote NOUVELLE_IP
   La destination par défaut est /opt/project-nomad.
5. Ouvrir http://NOUVELLE_IP:8080 et vérifier cartes, Kiwix, Kolibri et Homebox.

La restauration refuse une installation non vide et les conteneurs Nomad déjà présents.
Les images incluses permettent la restauration sans retéléchargement après installation
préalable de Docker et Python. Les fichiers sont vérifiés par empreintes SHA-256.
Le contrôle d’archives et des bases a été effectué ; une restauration complète sur une
machine de remplacement reste un test distinct, jamais exécuté sur la machine active.
''')
        metadata = json.loads((bundle / 'manifest.json').read_text())
        names = ['images.tar','donnees.tar','manifest.json','verification.json','migration.py','restaurer.sh','RESTAURATION.txt']
        sums = {name: metadata['checksums'].get(name) or original_hash(bundle/name) for name in names}
        (bundle / 'SHA256SUMS').write_text(''.join(f'{value}  {name}\n' for name,value in sums.items()))
        migration.wait_admin()
        for port in [8090,8310,8470]:
            with migration.urllib.request.urlopen(f'http://127.0.0.1:{port}/',timeout=30) as response:
                if response.status != 200: raise RuntimeError('Application indisponible après sauvegarde.')
        status('complete', destination=str(bundle), zim_files=summary['zim_files'], terrain_tiles=summary['terrain_tiles'], archive_bytes=summary['archive_bytes'])
        print('Sauvegarde complète vérifiée :',bundle,flush=True)
    except BaseException:
        status('failed', destination=str(bundle))
        raise


if __name__ == '__main__': main()
