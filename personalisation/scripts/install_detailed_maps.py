#!/usr/bin/env python3
"""Préparer puis installer les cartes détaillées sans arrêter NOMAD."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request

from index_detailed_terrain import terrain_index

ASSETS = [
    'outdoor/dem-index.json', 'dem-sampling.mjs', 'detail.js', 'contour-worker.js',
    'outdoor/slopes-worker.js', 'outdoor/outdoor.js', 'attribution.html', 'topo.js',
    'detail-profile.json',
]
ROOT = Path('/opt/project-nomad/storage/maps/france-topo')
STATUS = Path('/var/tmp/nomad-map-upgrade-status.json')
EXPECTED = {'buildings': 51482925, 'roads': 20558380}


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        while data := stream.read(8 * 1024 * 1024):
            result.update(data)
    return result.hexdigest()


def atomic_json(path, value):
    descriptor, name = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare(directory, target):
    archive = directory / 'france-detail.pmtiles'
    receipt = json.loads(archive.with_suffix('.pmtiles.json').read_text())
    if receipt['bbox'] is not None or receipt['features'] != EXPECTED:
        raise ValueError('La carte détaillée nationale n’est pas encore prête.')
    if archive.stat().st_size != receipt['size_bytes'] or digest(archive) != receipt['sha256']:
        raise ValueError('L’archive nationale diffère de sa référence.')
    ready = json.loads((directory / 'terrain-ready.json').read_text())
    index, count, size = terrain_index([target / 'dem', directory / 'dem'])
    _, new_count, new_size = terrain_index([directory / 'dem'])
    if new_count != sum(item['tiles'] for item in ready) or new_size != sum(item['bytes'] for item in ready):
        raise ValueError('Le relief extrait ne correspond pas au bilan de préparation.')
    atomic_json(directory / 'dem-index.json', index)
    asset_directory = directory / 'upgrade-assets'
    asset_directory.mkdir(exist_ok=True)
    repo_assets = Path(__file__).resolve().parents[1] / 'cartes'
    source_manifest = json.loads((repo_assets.parent / 'manifestes/france-detail.json').read_text())
    atomic_json(directory / 'detail-profile.json', source_manifest['offline_profile'])
    files = {}
    for name in ASSETS:
        source = directory / 'dem-index.json' if name == 'outdoor/dem-index.json' else directory / name if name == 'detail-profile.json' else repo_assets / name
        destination = asset_directory / name
        destination.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source, destination)
        files[name] = {'sha256': digest(destination), 'previous': digest(target / name) if (target / name).is_file() else None}
    inventory = directory / 'dem-inventory.jsonl'
    with inventory.open('w') as stream:
        for number, path in enumerate(sorted((directory / 'dem').glob('*/*/*.webp')), 1):
            if path.is_symlink() or path.parent.parent.name not in ['13', '14']:
                raise ValueError('Fichier de relief inattendu : ' + str(path))
            stream.write(json.dumps([str(path.relative_to(directory / 'dem')), path.stat().st_size, digest(path)]) + '\n')
            if number % 50000 == 0:
                print(f'Empreintes du relief préparées : {number}/{new_count}', flush=True)
    profile = json.loads((asset_directory / 'detail-profile.json').read_text())
    if profile['vector_url'] != '/france-topo/detail/france-detail.bin':
        raise ValueError('L’archive de détail doit rester séparée des fonds de carte.')
    manifest = {
        'prepared_at': datetime.now(timezone.utc).isoformat(), 'assets': files,
        'archive': receipt, 'terrain_tiles': new_count, 'terrain_bytes': new_size,
        'total_terrain_tiles': count, 'total_terrain_bytes': size,
        'inventory_sha256': digest(inventory),
        'terrain_sources': [item for name in ['terrain-estimates.json', 'terrain-extra-estimates.json']
                            if (directory / name).exists()
                            for item in json.loads((directory / name).read_text())],
        'terrain_footprint_sha256': digest(directory / 'terrain-region.geojson')
                                  if (directory / 'terrain-region.geojson').exists() else None,
    }
    atomic_json(directory / 'upgrade-manifest.json', manifest)
    print(f'Installation préparée : {new_count} tuiles de relief et {archive.stat().st_size / 1e9:.2f} Go de rues/bâtiments.', flush=True)


def verify_inventory(directory, manifest, progress=None):
    inventory = directory / 'dem-inventory.jsonl'
    if digest(inventory) != manifest['inventory_sha256']:
        raise ValueError('Inventaire de contrôle modifié.')
    count = size = 0
    with inventory.open() as stream:
        for line in stream:
            name, expected_size, expected_hash = json.loads(line)
            relative = Path(name)
            if relative.is_absolute() or '..' in relative.parts or len(relative.parts) != 3 or relative.parts[0] not in ['13', '14']:
                raise ValueError('Chemin de relief incorrect.')
            path = directory / 'dem' / relative
            if path.is_symlink() or path.stat().st_size != expected_size or digest(path) != expected_hash:
                raise ValueError('Tuile différente de sa référence : ' + name)
            count += 1
            size += expected_size
            if count % 25000 == 0:
                print(f'Relief contrôlé : {count}/{manifest["terrain_tiles"]} tuiles', flush=True)
                if progress:
                    progress(count)
    if count != manifest['terrain_tiles'] or size != manifest['terrain_bytes']:
        raise ValueError('Inventaire incomplet.')
    # Reject additional, non-inventoried files before moving entire directories.
    _, actual_count, actual_size = terrain_index([directory / 'dem'])
    if actual_count != count or actual_size != size:
        raise ValueError('Le contenu du dossier de relief a changé.')
    if progress:
        progress(count)


def install(directory, target, status=STATUS):
    if os.geteuid() != 0:
        raise PermissionError('Lancer cette installation avec sudo dans un terminal indépendant.')
    lock = (target / '.detail-upgrade.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    manifest = json.loads((directory / 'upgrade-manifest.json').read_text())
    installed = target / 'detail/installed.json'
    installed_archive = target / 'detail/france-detail.bin'
    if installed.exists() and json.loads(installed.read_text()) == manifest and installed_archive.exists():
        programs_match = all((target / name).is_file() and digest(target / name) == reference['sha256']
                             for name, reference in manifest['assets'].items())
        _, count, size = terrain_index([target / 'dem'])
        if (programs_match and digest(installed_archive) == manifest['archive']['sha256']
                and count == manifest['total_terrain_tiles'] and size == manifest['total_terrain_bytes']):
            atomic_json(status, {'state': 'complete', 'already_installed': True, 'terrain_tiles': count,
                                 'added_terrain_tiles': manifest['terrain_tiles'],
                                 'archive_bytes': manifest['archive']['size_bytes']})
            print('Ces cartes détaillées sont déjà installées. Recharger la page Carte dans NOMAD.', flush=True)
            lock.close()
            return
    backup = target.parent / ('france-topo-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    moved = []
    modified = []
    new_detail_directory = False
    state = {'state': 'checking', 'pid': os.getpid(), 'backup': str(backup)}
    atomic_json(status, state)
    try:
        archive = directory / 'france-detail.pmtiles'
        if manifest['archive']['bbox'] is not None or manifest['archive']['features'] != EXPECTED:
            raise ValueError('Archive nationale non validée.')
        if archive.stat().st_size != manifest['archive']['size_bytes'] or digest(archive) != manifest['archive']['sha256']:
            raise ValueError('Archive vectorielle différente de sa référence.')
        for name, reference in manifest['assets'].items():
            if name not in ASSETS or digest(directory / 'upgrade-assets' / name) != reference['sha256']:
                raise ValueError('Programme de carte modifié : ' + name)
            previous = digest(target / name) if (target / name).is_file() else None
            if previous != reference['previous']:
                raise ValueError('La carte installée a changé depuis la préparation : ' + name)
        if set(manifest['assets']) != set(ASSETS):
            raise ValueError('Liste des programmes incomplète.')
        for zoom in ['13', '14']:
            if (target / 'dem' / zoom).exists():
                raise FileExistsError('Du relief détaillé existe déjà au niveau ' + zoom)
        if (target / 'detail/france-detail.bin').exists():
            raise FileExistsError('Une archive de détail existe déjà.')
        if directory.stat().st_dev != target.stat().st_dev:
            raise ValueError('Les données préparées doivent être sur le même disque pour un transfert atomique.')
        print('Contrôle intégral du relief et de l’archive nationale…', flush=True)
        def progress(count):
            state['checked_terrain_tiles'] = count
            atomic_json(status, state)
        verify_inventory(directory, manifest, progress)
        backup.mkdir(mode=0o755)
        for name, reference in manifest['assets'].items():
            if reference['previous'] is not None:
                saved = backup / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target / name, saved)
        atomic_json(backup / 'restore.json', {'previous': {name: ref['previous'] for name, ref in manifest['assets'].items()}})
        state['state'] = 'installing'
        atomic_json(status, state)
        # Data first, index and programs next, profile last. No server restart is needed.
        for zoom in ['13', '14']:
            source, destination = directory / 'dem' / zoom, target / 'dem' / zoom
            source.rename(destination)
            moved.append((source, destination))
        detail = target / 'detail'
        if not detail.exists():
            detail.mkdir(mode=0o755)
            new_detail_directory = True
        destination = detail / 'france-detail.bin'
        archive.rename(destination)
        destination.chmod(0o644)
        moved.append((archive, destination))
        for name in ASSETS:
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(destination.name + '.upgrade')
            shutil.copyfile(directory / 'upgrade-assets' / name, temporary)
            temporary.chmod(0o644)
            temporary.replace(destination)
            modified.append(name)
        state['state'] = 'verifying'
        atomic_json(status, state)
        request = urllib.request.Request('http://127.0.0.1:8080/france-topo/detail/france-detail.bin', headers={'Range': 'bytes=0-126'})
        with urllib.request.urlopen(request, timeout=30) as response:
            header = response.read(128)
            if response.status != 206 or header[:7] != b'PMTiles' or len(header) != 127:
                raise ValueError('Le serveur ne fournit pas correctement les extraits de la carte.')
        with urllib.request.urlopen('http://127.0.0.1:8080/france-topo/detail-profile.json', timeout=30) as response:
            if json.load(response) != json.loads((directory / 'detail-profile.json').read_text()):
                raise ValueError('Le profil détaillé installé n’est pas servi correctement.')
        for name, reference in manifest['assets'].items():
            if digest(target / name) != reference['sha256']:
                raise ValueError('Vérification finale incorrecte : ' + name)
        _, count, size = terrain_index([target / 'dem'])
        if count != manifest['total_terrain_tiles'] or size != manifest['total_terrain_bytes']:
            raise ValueError('Le relief installé est incomplet.')
        atomic_json(target / 'detail/installed.json', manifest)
        state.update(state='complete', terrain_tiles=count, added_terrain_tiles=manifest['terrain_tiles'], archive_bytes=manifest['archive']['size_bytes'])
        atomic_json(status, state)
        print('Cartes détaillées installées et vérifiées. Recharger la page Carte dans NOMAD.', flush=True)
    except BaseException as error:
        rollback_errors = []
        for name in reversed(modified):
            try:
                if manifest['assets'][name]['previous'] is None:
                    (target / name).unlink(missing_ok=True)
                else:
                    shutil.copy2(backup / name, target / name)
            except Exception as rollback_error:
                rollback_errors.append(str(rollback_error))
        for source, destination in reversed(moved):
            try:
                destination.rename(source)
            except Exception as rollback_error:
                rollback_errors.append(str(rollback_error))
        if new_detail_directory:
            try:
                (target / 'detail').rmdir()
            except OSError:
                pass
        state.update(state='failed', error=str(error), rollback_errors=rollback_errors)
        atomic_json(status, state)
        raise
    finally:
        lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--prepare', action='store_true')
    parser.add_argument('--target', type=Path, default=ROOT)
    args = parser.parse_args()
    directory = args.directory.resolve()
    if args.prepare:
        prepare(directory, args.target)
    else:
        install(directory, args.target)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('Installation arrêtée : ' + str(error), file=sys.stderr, flush=True)
        sys.exit(1)
