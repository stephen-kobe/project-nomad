#!/usr/bin/env python3
"""Maintenance française, sauvegarde privée et prérequis hors ligne, avec reprise."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

import installer
import migration

REPO = Path(__file__).resolve().parents[2]
ROOT = Path('/opt/project-nomad')
WORK = REPO.parent / 'maintenance-20261209'
CHECKPOINT = Path('/var/backups/nomad/maintenance-20261209')
STATUS = WORK / 'etat.json'
TARGETS = {'nomad_kolibri_2': '0.19.5', 'nomad_homebox': '0.27.1'}
SELECTED = {'storage/homebox/homebox.db': {'users', 'items', 'entities', 'tags', 'labels', 'locations', 'attachments', 'groups'},
            'storage/kolibri-gen2/db.sqlite3': {'kolibriauth_facilityuser', 'kolibriauth_facility', 'content_contentnode'}}


def run(*args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def output(*args):
    return subprocess.check_output(list(map(str, args)), text=True)


def atomic(path, value, public=False):
    fd, temporary = tempfile.mkstemp(prefix='.maintenance-', dir=path.parent)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        os.fchmod(stream.fileno(), 0o644 if public else 0o600)
    os.replace(temporary, path)


def status(stage, **details):
    atomic(STATUS, {'stage': stage, 'updated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **details}, True)
    print(stage, flush=True)


def api(path, payload=None):
    request = urllib.request.Request('http://127.0.0.1:8080/api/' + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=1800) as response:
        return json.load(response)


def containers():
    ids = output('docker', 'ps', '-aq').split()
    return [c for c in json.loads(output('docker', 'inspect', *ids)) if migration.is_nomad(c)] if ids else []


def database_records(path, reference=None):
    result = {}
    with contextlib.closing(sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True)) as connection:
        if connection.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise RuntimeError('Base SQLite incorrecte : ' + path.name)
        names = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        chosen = set(reference) if reference is not None else SELECTED[next(n for n in SELECTED if path.name == Path(n).name)]
        if reference is not None and not chosen <= names:
            raise RuntimeError('Table des comptes ou de l’inventaire absente après mise à jour.')
        for name in sorted(names & chosen):
            quoted = '"' + name.replace('"', '""') + '"'
            actual_columns = [r[1] for r in connection.execute('PRAGMA table_info(' + quoted + ')')]
            columns = reference[name]['columns'] if reference is not None else actual_columns
            # Ces horodatages peuvent changer au démarrage, sans modification de compte.
            columns = [c for c in columns if c not in {'updated_at', 'last_login', 'last_interaction_timestamp'}]
            if not set(columns) <= set(actual_columns):
                raise RuntimeError('Colonne utilisateur supprimée : ' + name)
            fields = ','.join('"' + c.replace('"', '""') + '"' for c in columns)
            rows = connection.execute('SELECT ' + fields + ' FROM ' + quoted).fetchall()
            # Kolibri peut réindexer les contenus ; leur nombre reste contrôlé.
            signature = None if name == 'content_contentnode' else hashlib.sha256(json.dumps(
                sorted(json.dumps(r, default=str, ensure_ascii=False) for r in rows), ensure_ascii=False).encode()).hexdigest()
            result[name] = {'columns': columns, 'rows': len(rows), 'sha256': signature}
    return result


def content_inventory():
    result = {}
    for folder in ['storage/maps', 'storage/zim', 'storage/kolibri-gen2/content/storage']:
        entries = []
        for path in sorted((ROOT / folder).rglob('*')):
            if path == ROOT / 'storage/maps/france-topo/profile.json':
                continue  # Marqueur d’activation ; les données et programmes restent contrôlés.
            if path.is_file() and not path.is_symlink():
                stat = path.stat()
                entries.append([str(path.relative_to(ROOT)), stat.st_size, stat.st_mtime_ns])
        result[folder] = {'files': len(entries), 'bytes': sum(x[1] for x in entries),
                          'sha256_inventory': hashlib.sha256(json.dumps(entries).encode()).hexdigest()}
    zims = list((ROOT / 'storage/zim').glob('*.zim'))
    result['zim_files'] = len(zims)
    result['english_zim_files'] = sum('_en_' in p.name for p in zims)
    return result


def verify_maps():
    maps = ROOT / 'storage/maps/france-topo'
    with urllib.request.urlopen('http://127.0.0.1:8080/france-topo/profile.json', timeout=30) as response:
        if not json.load(response).get('ready'):
            raise RuntimeError('Les couches cartographiques françaises ne sont pas activées.')
    manifest = json.loads((maps / 'detail/installed.json').read_text())
    archive = maps / 'detail/france-detail.bin'
    if migration.sha256(archive) != manifest['archive']['sha256']:
        raise RuntimeError('Empreinte de la carte IGN incorrecte.')
    for name, reference in manifest['assets'].items():
        if migration.sha256(maps / name) != reference['sha256']:
            raise RuntimeError('Programme cartographique modifié : ' + name)
    tiles = list((maps / 'dem').glob('*/*/*.webp'))
    if len(tiles) != manifest['total_terrain_tiles']:
        raise RuntimeError('Relief incomplet.')
    with urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8080/france-topo/detail/france-detail.bin',
            headers={'Range': 'bytes=7000000000-7000000126'}), timeout=30) as response:
        with archive.open('rb') as stream:
            stream.seek(7000000000)
            if response.status != 206 or response.read() != stream.read(127):
                raise RuntimeError('Lecture HTTP de la carte incorrecte.')
    for name in ['detail-profile.json', 'detail.js', 'topo.js', 'outdoor/dem-index.json']:
        with urllib.request.urlopen('http://127.0.0.1:8080/france-topo/' + name, timeout=30) as response:
            if response.status != 200:
                raise RuntimeError('Ressource cartographique indisponible : ' + name)
    return {'national_map_sha256_verified': True, 'terrain_tiles': len(tiles), 'http_range_verified': True}


def health():
    migration.wait_admin()
    result = {}
    for name, port in [('Nomad', 8080), ('Kiwix', 8090), ('Kolibri', 8310), ('Homebox', 8470)]:
        for attempt in range(120):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=10) as response:
                    if response.status != 200:
                        raise RuntimeError('HTTP incorrect')
                result[name] = 200
                break
            except Exception:
                if attempt == 119:
                    raise RuntimeError('Application indisponible : ' + name)
                time.sleep(2)
    return result


def checkpoint():
    health()
    previous = Path('/var/backups/nomad/nomad-20261201-175020')
    if not (previous / 'manifest.json').exists():
        raise RuntimeError('Sauvegarde de retour du 1er décembre introuvable.')
    state = containers()
    size = sum(p.stat().st_size for p in ROOT.rglob('*') if p.is_file() and not p.is_symlink())
    images = {c['Image'] for c in state}
    image_size = sum(json.loads(output('docker', 'image', 'inspect', image))[0]['Size'] for image in images)
    required = (size + image_size) * 1.1 + 8 * 2**30
    if shutil.disk_usage(CHECKPOINT).free < required:
        raise RuntimeError('Espace insuffisant pour conserver l’ancienne sauvegarde et en créer une nouvelle : prévoir %.1f Gio libres.' % (required / 2**30))
    atomic(CHECKPOINT / 'conteneurs-avant.json', state)
    for c in state:
        run('docker', 'tag', c['Image'], 'nomad-retour-20261209:' + c['Image'].split(':')[-1][:16])
    for name in ['compose.yml', 'compose.override.yml']:
        if (ROOT / name).exists():
            shutil.copy2(ROOT / name, CHECKPOINT / name)
    content = content_inventory()
    if content['english_zim_files'] != 35 or content['zim_files'] < 44:
        raise RuntimeError('Inventaire des contenus différent de la référence attendue.')
    atomic(CHECKPOINT / 'contenus-avant.json', content)
    running = [c['Id'] for c in state if c['State']['Running']]
    try:
        if running:
            run('docker', 'stop', '--time', '60', *running)
        database_paths = ['mysql', 'redis', 'storage/homebox']
        database_paths += [str(p.relative_to(ROOT)) for p in (ROOT / 'storage/kolibri-gen2').iterdir()
                           if p.is_file() and ('.sqlite3' in p.name or p.suffix in {'.db', '.sqlite'})]
        run('tar', *migration.MYSQL_SOCKET_EXCLUDES, '--numeric-owner', '--acls', '--xattrs',
            '-cpf', CHECKPOINT / 'bases-avant.tar', '-C', ROOT, *database_paths)
        records = {name: database_records(ROOT / name) for name in SELECTED}
        atomic(CHECKPOINT / 'comptes-inventaire-avant.json', records)
    finally:
        core = [c['Id'] for c in state if c['Id'] in running and c['Name'] in ['/nomad_mysql', '/nomad_redis']]
        if core:
            run('docker', 'start', *core)
        others = [x for x in running if x not in core]
        if others:
            run('docker', 'start', *others)
    health()


def update_ubuntu():
    run('apt-get', 'update')
    environment = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'NEEDRESTART_MODE': 'a'}
    run('apt-get', '--no-remove', '--with-new-pkgs', '-o', 'Dpkg::Options::=--force-confold', '-y', 'upgrade', env=environment)
    run('dpkg', '--audit')
    health()


def update_nomad():
    if json.loads((REPO / 'package.json').read_text())['version'] != '1.35.3':
        raise RuntimeError('Les sources ne correspondent pas à la version préparée.')
    image = installer.build_image()
    run('docker', 'run', '--rm', '--network', 'none', '--entrypoint', 'node', '-v',
        str(REPO) + ':/verification:ro', image, '--test', '/verification/personalisation/tests/dem-sampling.test.mjs')
    # Les ressources déjà installées sont conservées exactement, sans prepare_maps().
    original = json.loads(output('docker', 'compose', '--project-directory', ROOT, 'config', '--format', 'json'))
    try:
        migration.ensure_map_readiness(ROOT)
        installer.configure_compose(ROOT, image, '192.168.1.228', True)
        run('docker', 'compose', '--project-directory', ROOT, 'up', '-d', '--pull', 'never')
        health()
        version = api('system/latest-version')['currentVersion']
        if version != '1.35.3-fr.1':
            raise RuntimeError('Version personnalisée non confirmée : ' + str(version))
        updater = original['services'].get('updater', {}).get('container_name')
        if updater:
            run('docker', 'stop', updater)
    except BaseException:
        for name in ['compose.yml', 'compose.override.yml']:
            saved = CHECKPOINT / name
            if saved.exists():
                shutil.copyfile(saved, ROOT / name)
                os.chmod(ROOT / name, 0o600)
        run('docker', 'compose', '--project-directory', ROOT, 'up', '-d', '--pull', 'never')
        raise


def update_apps():
    for name, target in TARGETS.items():
        services = api('system/services')
        item = next(s for s in services if s['service_name'] == name)
        if item['container_image'].rsplit(':', 1)[-1] != target:
            response = api('system/services/update', {'service_name': name, 'target_version': target})
            if not response.get('success'):
                raise RuntimeError('Mise à jour refusée : ' + name)
        health()
        actual = json.loads(output('docker', 'inspect', name))[0]['Config']['Image']
        if actual.rsplit(':', 1)[-1] != target:
            raise RuntimeError('Version non confirmée : ' + name)


def verify_installation():
    applications = health()
    old = json.loads((CHECKPOINT / 'contenus-avant.json').read_text())
    if content_inventory() != old:
        raise RuntimeError('Les fichiers de cartes ou de contenus ont changé ; examiner le bilan privé.')
    reference = json.loads((CHECKPOINT / 'comptes-inventaire-avant.json').read_text())
    for name, records in reference.items():
        if database_records(ROOT / name, records) != records:
            raise RuntimeError('Les comptes ou l’inventaire ont changé : ' + name)
    maps = verify_maps()
    state = containers()
    active = {c['Name'].lstrip('/'): c for c in state}
    for name in ['nomad_admin', 'nomad_mysql', 'nomad_redis', 'nomad_kiwix_server', 'nomad_kolibri_2', 'nomad_homebox']:
        if not active[name]['State']['Running'] or active[name]['HostConfig']['RestartPolicy']['Name'] not in {'unless-stopped', 'always'}:
            raise RuntimeError('Démarrage automatique non confirmé : ' + name)
    if output('systemctl', 'is-enabled', 'docker').strip() != 'enabled':
        raise RuntimeError('Docker ne se lance pas au démarrage.')
    # Le français doit être compilé dans les nouvelles ressources, sans montage ancien.
    french = output('docker', 'exec', 'nomad_admin', 'sh', '-c',
        "find /app/public/assets -name '*.js' -exec grep -l 'Bibliothèque' {} + | head -1")
    if not french.strip():
        raise RuntimeError('Libellés français absents des ressources compilées.')
    result = {'applications': applications, 'maps': maps, 'contents_unchanged': True,
              'accounts_and_inventory_unchanged': True, 'french_ui_present': True,
              'automatic_start_configured': True, 'versions': {c['Name']: c['Config']['Image'] for c in state},
              'zim_files': old['zim_files'], 'english_zim_files': old['english_zim_files']}
    atomic(CHECKPOINT / 'verification-installation.json', result)
    return result


def clean_new_build_cache():
    """Retirer uniquement les images temporaires de cette compilation, sans forcer."""
    for attempt in range(40):
        ids = output('docker', 'image', 'ls', '-q', '--filter', 'dangling=true').split()
        removed = False
        for image in set(ids):
            value = json.loads(output('docker', 'image', 'inspect', image))[0]
            # Les dates Docker sont en UTC ; le travail a commencé à 17:56 CET.
            if value.get('RepoTags') or value['Created'] < '2026-12-09T16:56:00':
                continue
            result = subprocess.run(['docker', 'image', 'rm', '--no-prune', image], capture_output=True, text=True)
            removed |= result.returncode == 0
        if not removed:
            return


def prepare_offline():
    source = REPO / 'personalisation/reprise/hors-ligne'
    runtime = WORK / 'hors-ligne'
    runtime.mkdir(exist_ok=True)
    process_file = runtime / 'vm/process.json'
    if process_file.exists():
        process = json.loads(process_file.read_text())
        proc = Path('/proc') / str(process['pid'])
        if proc.exists() and proc.joinpath('stat').read_text().split()[2] != 'Z':
            if str(runtime / 'outils/root/usr/bin/qemu-system-x86_64').encode() not in proc.joinpath('cmdline').read_bytes():
                raise RuntimeError('Le numéro de processus de la VM a été réutilisé ; ne rien arrêter automatiquement.')
            run('python3', '-c', 'import vm_control as v; v.shutdown()', cwd=runtime)
    if (runtime / 'vm').exists():
        shutil.rmtree(runtime / 'vm')
    # Chaque collecte doit contenir une seule version de chaque paquet.
    for path in (runtime / 'prerequis-offline/debs').glob('*.deb'):
        path.unlink()
    if (runtime / 'outils').exists():
        shutil.rmtree(runtime / 'outils')
    clean_new_build_cache()
    for path in source.glob('*.py'):
        shutil.copyfile(path, runtime / path.name)
    for folder in ['apt/lists/partial', 'outils/debs/partial', 'vm', 'prerequis-offline/debs/partial']:
        (runtime / folder).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / 'prerequis-offline/installer-hors-ligne.sh', runtime / 'prerequis-offline/installer-hors-ligne.sh')
    run('python3', runtime / 'preparer.py')
    for deb in (runtime / 'outils/debs').glob('*.deb'):
        run('dpkg-deb', '-x', deb, runtime / 'outils/root')
    # Première empreinte pour l’installation ; la seconde couvrira aussi le rapport.
    run('python3', runtime / 'empreintes_kit.py')
    code = """import vm_control as v
v.initialize()
v.boot(v.VM/'baseline.qcow2')
try:
 v.ready()
 p=v.ssh('cloud-init status --wait',timeout=300)
 p.check_returncode()
finally:
 v.shutdown()
"""
    run('python3', '-c', code, cwd=runtime)
    run('python3', runtime / 'tester_paquets.py')
    run('python3', runtime / 'empreintes_kit.py')
    report = json.loads((runtime / 'prerequis-offline/TEST-HORS-LIGNE.json').read_text())
    if report['state'] != 'complete' or not report['internet_blocked']:
        raise RuntimeError('Le test réel du lot hors ligne a échoué.')
    run('sha256sum', '-c', 'SHA256SUMS', cwd=runtime / 'prerequis-offline')
    # Uniquement les fichiers temporaires créés par cette maintenance, VM arrêtée.
    for folder in ['vm', 'outils', 'apt']:
        shutil.rmtree(runtime / folder)
    return report


def make_backup(journal):
    if journal.get('backup'):
        return Path(journal['backup'])
    # Le programme existant contrôle la marge avant d’arrêter les applications.
    run('python3', REPO / 'personalisation/scripts/backup_complete.py')
    info = json.loads(Path('/var/tmp/nomad-backup-status.json').read_text())
    if info['stage'] != 'complete':
        raise RuntimeError('La sauvegarde n’est pas complète.')
    bundle = Path(info['destination'])
    journal['backup'] = str(bundle)
    atomic(CHECKPOINT / 'journal.json', journal)
    return bundle


def restoration_document(bundle, verification, package_info):
    return f'''# Restaurer Nomad entièrement hors ligne

Sauvegarde privée créée le {time.strftime('%d/%m/%Y')} : **{bundle.name}**.
Nomad 1.35.3-fr.1, Kolibri 0.19.5, Homebox 0.27.1 ; personnalisations françaises et cartes conservées.

## Éléments indispensables

Conserver ce dossier entier sur un autre disque : `donnees.tar`, `images.tar`,
`manifest.json`, `migration.py`, `verification.json`, `restaurer.sh`, les empreintes,
`prerequis-offline/`, ce guide et `RAPPORT-MISE-A-JOUR.json`.
Le lot public Docker ne remplace pas la sauvegarde : celle-ci contient les cartes,
les contenus, les comptes, leurs mots de passe et l’inventaire Homebox.
Le dossier contient des secrets : ne jamais le publier sur GitHub.
Une copie sur le disque actuel ne protège pas contre la panne de ce disque.

## Machine de remplacement

Ubuntu **26.04 amd64** déjà installé, compte administrateur avec sudo et Python 3.
Prévoir 150 Gio libres pour l’installation, en plus de la place de cette sauvegarde.
Docker peut être absent ; aucun accès Internet n’est nécessaire.
La destination doit être vide et aucun conteneur Nomad ne doit exister.
Ne pas tester la restauration sur la machine Nomad active.

## Vérifier et installer les prérequis

Copier la sauvegarde sur un support disponible, déconnecter Internet, puis adapter :

```bash
SAUVEGARDE='{bundle}'
INSTALLATION='/opt/project-nomad'
NOUVELLE_IP='192.168.1.228'
sudo sh -c 'cd "$1" && sha256sum -c SHA256SUMS && sha256sum -c SHA256SUMS-COMPLEMENTS' sh "$SAUVEGARDE"
sudo bash "$SAUVEGARDE/prerequis-offline/installer-hors-ligne.sh"
sudo docker version
sudo docker compose version
sudo systemctl is-enabled docker
```

Le lot contient {len(package_info['packages'])} paquets ({package_info['total_bytes']/1e6:.2f} Mo).
Il a été collecté dans les dépôts Ubuntu signés, puis installé réellement dans une
VM Ubuntu sans Docker, avec les accès Internet bloqués. L’installateur vérifie les
empreintes et n’utilise que les fichiers locaux. Ne pas utiliser `apt update`,
`docker pull`, `git clone` ou un script distant pendant la restauration.

## Restaurer les applications et leurs données

```bash
sudo python3 "$SAUVEGARDE/migration.py" restaurer "$SAUVEGARDE" \\
  --ancien-hote 192.168.1.228 --nouvel-hote "$NOUVELLE_IP" --installation "$INSTALLATION"
```

L’outil vérifie les archives, refuse une destination non vide, charge les images
locales, extrait les données et redémarre les applications sans téléchargement.
Les comptes et mots de passe sont ceux enregistrés au moment de la sauvegarde.
Si une empreinte ou une dépendance échoue, arrêter et conserver le message.
Ne pas supprimer une installation existante pour contourner un refus.

## Contrôler la reprise, Internet toujours coupé

- Nomad : `http://ADRESSE:8080`, tableau de bord en français.
- Cartes : ouvrir Paris à fort zoom, puis les chemins et le relief à Chamonix.
- Kiwix : `http://ADRESSE:8090`, {verification['zim_files']} archives dont {verification['english_zim_files']} anglaises ; ouvrir un article français et un anglais.
- Kolibri : `http://ADRESSE:8310`, connexion avec un compte existant et lecture d’un cours.
- Homebox : `http://ADRESSE:8470`, connexion et vérification de l’inventaire.
- Redémarrer la machine de remplacement et vérifier de nouveau ces applications et les cartes.

Les conteneurs utilisent une politique de redémarrage automatique et Docker est
activé au démarrage. La réservation DHCP doit être adaptée au matériel de la
machine de remplacement si l’adresse 192.168.1.228 doit être conservée.
Ne pas allumer deux machines avec cette même adresse.

## Contrôles effectués pour cette sauvegarde

`RAPPORT-MISE-A-JOUR.json` décrit les versions installées, les contrôles HTTP,
les comptes et l’inventaire conservés, les empreintes de l’archive IGN, le relief,
les contenus et le démarrage automatique configuré. `verification.json` contrôle
les fichiers essentiels et l’intégrité des bases SQLite extraites de l’archive.
Les archives principales sont couvertes par SHA-256 ; les compléments aussi.
`prerequis-offline/TEST-HORS-LIGNE.json` décrit le test réel des prérequis sans Internet.

Ce contrôle ne prétend pas avoir restauré intégralement cette nouvelle sauvegarde
ni redémarré la machine active. Le test complet du 2 décembre concernait la
sauvegarde précédente et les versions précédentes ; il reste un test historique.
Une restauration intégrale de cette sauvegarde exige une machine de remplacement
ou une VM avec suffisamment d’espace, sans toucher à la production.
'''


def complete_backup(bundle, journal):
    kit = WORK / 'hors-ligne/prerequis-offline'
    destination = bundle / 'prerequis-offline'
    shutil.copytree(kit, destination, dirs_exist_ok=True, ignore=shutil.ignore_patterns('lock', 'partial'))
    run('sha256sum', '-c', 'SHA256SUMS', cwd=destination)
    packages = json.loads((destination / 'PAQUETS.json').read_text())
    verification = json.loads((bundle / 'verification.json').read_text())
    if verification['english_zim_files'] != 35:
        raise RuntimeError('Les 35 archives anglaises ne sont pas dans la sauvegarde.')
    if verification['terrain_tiles'] != 291584:
        raise RuntimeError('Les tuiles de relief sauvegardées sont incomplètes.')
    (bundle / 'RESTAURATION.md').write_text(restoration_document(bundle, verification, packages))
    (bundle / 'RESTAURATION.txt').write_text('Suivre RESTAURATION.md pour restaurer entièrement hors ligne depuis Ubuntu 26.04 amd64.\nConserver ce dossier complet, y compris prerequis-offline/. Données privées : ne pas publier.\n')
    lines = (bundle / 'SHA256SUMS').read_text().splitlines()
    (bundle / 'SHA256SUMS').write_text('\n'.join(migration.sha256(bundle / 'RESTAURATION.txt') + '  RESTAURATION.txt'
        if line.endswith('  RESTAURATION.txt') else line for line in lines) + '\n')
    report = {'state': 'complete', 'finished_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'backup': str(bundle), 'installation': journal['verification'],
              'offline_prerequisites': journal['offline_test'], 'previous_backup_preserved': True,
              'full_restore_of_this_snapshot_tested': False,
              'host_reboot_performed': False, 'reboot_required_by_ubuntu': Path('/var/run/reboot-required').exists()}
    atomic(bundle / 'RAPPORT-MISE-A-JOUR.json', report)
    atomic(WORK / 'resultat.json', report, True)
    names = [p for p in destination.rglob('*') if p.is_file()]
    names += [bundle / 'RESTAURATION.md', bundle / 'RAPPORT-MISE-A-JOUR.json']
    for name in ['VERIFICATION-CARTES-HORS-LIGNE.json', 'complements.json']:
        source = WORK / name
        if source.exists():
            data = json.loads(source.read_text())
            if data.get('state') != 'complete':
                raise RuntimeError('Un contrôle complémentaire reste incomplet : ' + name)
            shutil.copyfile(source, bundle / name)
            names.append(bundle / name)
    (bundle / 'SHA256SUMS-COMPLEMENTS').write_text(''.join(migration.sha256(p) + '  ' + str(p.relative_to(bundle)) + '\n' for p in sorted(names)))
    run('sha256sum', '-c', 'SHA256SUMS-COMPLEMENTS', cwd=bundle)
    archive = WORK / ('nomad-prerequis-offline-ubuntu-26.04-amd64-' + time.strftime('%Y%m%d') + '.tar.gz')
    with tarfile.open(archive, 'w:gz') as stream:
        stream.add(kit, arcname='prerequis-offline', filter=lambda m: None if Path(m.name).name in {'lock', 'partial'} else m)
    os.chmod(archive, 0o644)
    (WORK / 'SHA256SUMS').write_text(migration.sha256(archive) + '  ' + archive.name + '\n')
    os.chmod(WORK / 'SHA256SUMS', 0o644)
    shutil.copyfile(bundle / 'RESTAURATION.md', WORK / 'RESTAURATION.md')
    os.chmod(WORK / 'RESTAURATION.md', 0o644)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', action='store_true')
    args = parser.parse_args()
    if args.plan:
        print('Ubuntu sans suppression de paquets ; Nomad 1.35.3-fr.1 ; Kolibri 0.19.5 ; Homebox 0.27.1.')
        print('Point de retour privé, cartes inchangées, contrôle des comptes et inventaire, test Docker hors ligne en VM, nouvelle sauvegarde complète.')
        print('La sauvegarde précédente reste conservée. Aucun redémarrage de la machine active, aucune publication de données privées.')
        print('Suivi :', STATUS)
        return
    if os.geteuid() != 0:
        parser.error('Lancer avec sudo depuis un terminal indépendant.')
    os.umask(0o077)
    WORK.mkdir(exist_ok=True)
    owner = WORK.parent.stat()
    os.chown(WORK, owner.st_uid, owner.st_gid)
    os.chmod(WORK, 0o755)
    CHECKPOINT.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open('/run/lock/nomad-maintenance-complete.lock', 'w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    log = (CHECKPOINT / 'maintenance.log').open('a', buffering=1)
    os.dup2(log.fileno(), 1)
    os.dup2(log.fileno(), 2)
    journal_path = CHECKPOINT / 'journal.json'
    journal = json.loads(journal_path.read_text()) if journal_path.exists() else {'completed': []}
    try:
        for key, label, action in [
            ('checkpoint', 'Conservation du point de retour et des comptes actuels', checkpoint),
            ('ubuntu', 'Installation des mises à jour Ubuntu', update_ubuntu),
            ('nomad', 'Compilation et installation de Nomad français 1.35.3', update_nomad),
            ('applications', 'Mise à jour de Kolibri et Homebox', update_apps),
            ('verification', 'Contrôle des applications, des cartes, des comptes et de l’inventaire', verify_installation),
            ('offline_test', 'Préparation et test réel du lot Docker sans Internet', prepare_offline),
        ]:
            if key not in journal['completed']:
                status(label)
                result = action()
                if result is not None:
                    journal[key] = result
                journal['completed'].append(key)
                atomic(journal_path, journal)
        status('Dernier contrôle des cartes, des comptes et des applications avant sauvegarde')
        journal['verification'] = verify_installation()
        atomic(journal_path, journal)
        status('Création et vérification de la nouvelle sauvegarde complète')
        bundle = make_backup(journal)
        status('Ajout du lot hors ligne, du guide et des rapports', backup=str(bundle))
        report = complete_backup(bundle, journal)
        health()
        atomic(journal_path, {**journal, 'state': 'complete'})
        status('complete', backup=str(bundle), versions={'nomad': '1.35.3-fr.1', **TARGETS},
               offline_package_test_passed=True, previous_backup_preserved=True,
               reboot_required=report['reboot_required_by_ubuntu'])
    except BaseException as error:
        status('failed', error=str(error), checkpoint=str(CHECKPOINT), completed=journal['completed'])
        raise


if __name__ == '__main__':
    main()
