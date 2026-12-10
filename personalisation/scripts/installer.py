#!/usr/bin/env python3
"""Installer ou mettre à jour le profil français de NOMAD depuis ce dépôt."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time
import urllib.request
from migration import private_json, rebase_shortcuts, relocate, sha256, wait_admin

REPO = Path(__file__).resolve().parents[2]
PROFILE = REPO / 'personalisation'


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def api(path, payload=None, method=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request('http://127.0.0.1:8080/api/' + path, data=data, method=method, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def download(url, destination, digest, size):
    if destination.exists():
        if destination.stat().st_size == size and sha256(destination) == digest:
            print('Déjà vérifié :', destination.name, flush=True)
            return
        raise ValueError('Un fichier existant diffère du manifeste : ' + str(destination))
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(destination.parent, 0o755)
    if shutil.disk_usage(destination.parent).free < size + 3 * 2**30:
        raise ValueError('Espace disque insuffisant pour ' + destination.name)
    partial = destination.with_suffix(destination.suffix + '.part')
    # Le fichier final n’apparaît qu’après vérification complète.
    request = urllib.request.Request(url, headers={'User-Agent': 'NOMAD-fr/1.0'})
    with urllib.request.urlopen(request, timeout=180) as response, partial.open('wb') as output:
        shutil.copyfileobj(response, output, 4 * 1024 * 1024)
    if partial.stat().st_size != size or sha256(partial) != digest:
        raise ValueError('Source modifiée ou téléchargement incomplet : ' + destination.name)
    partial.replace(destination)
    os.chmod(destination, 0o644)
    print('Téléchargé et vérifié :', destination.name, flush=True)


def install_app(name):
    services = api('system/services')
    if isinstance(services, dict):
        services = services.get('services', services.get('data', []))
    if not any(x['service_name'] == name and x.get('installed') for x in services):
        result = api('system/services/install', {'service_name': name})
        if not result.get('success'):
            raise RuntimeError('Installation refusée : ' + name)
    for _ in range(240):
        state = subprocess.run(['docker', 'inspect', '--format', '{{.State.Running}}', name], capture_output=True, text=True)
        if state.returncode == 0 and state.stdout.strip() == 'true':
            return
        time.sleep(3)
    raise RuntimeError('Application non démarrée : ' + name)


def prepare_maps(root):
    target = root / 'storage/maps/france-topo'
    shutil.copytree(PROFILE / 'cartes', target, dirs_exist_ok=True)
    # Les tuiles volumineuses sont transférées par la migration privée.
    (target / 'profile.json').write_text(json.dumps({'ready': (target / 'dem').is_dir(), 'source': 'profil-francais'}))


def build_image():
    commit = subprocess.check_output(['git', '-C', str(REPO), 'rev-parse', '--short=12', 'HEAD'], text=True).strip()
    image = 'nomad-fr:' + commit
    version = json.loads((REPO / 'package.json').read_text())['version'] + '-fr.1'
    run('docker', 'build', '--build-arg', 'VERSION=' + version, '--build-arg', 'VCS_REF=' + commit, '-t', image, str(REPO))
    return image


def configure_compose(root, image, host, updating):
    source = root / 'compose.yml' if updating else REPO / 'install/management_compose.yaml'
    command = ['docker', 'compose', '-f', str(source)]
    override = root / 'compose.override.yml'
    if updating and override.exists():
        command += ['-f', str(override)]
    command += ['config', '--format', 'json']
    config = json.loads(subprocess.check_output(command, text=True))
    config = relocate(config, '/opt/project-nomad', str(root))
    admin = config['services']['admin']
    admin['image'] = image
    admin['pull_policy'] = 'never'
    admin.pop('build', None)
    # Les fichiers compilés sont désormais produits par les sources françaises.
    admin['volumes'] = [v for v in admin['volumes'] if not (v.get('type') == 'bind' and v.get('target', '').startswith('/app/public/assets/') and (v.get('source', '').startswith(str(root / 'storage/ui-fr') + '/') or v.get('source', '').startswith(str(root / 'storage/maps/france-topo/nomad-map-patched.js'))))]
    if not updating:
        db_password = secrets.token_urlsafe(32)
        admin['environment'].update({'APP_KEY': secrets.token_urlsafe(32), 'DB_PASSWORD': db_password, 'URL': 'http://' + host + ':8080'})
        config['services']['mysql']['environment'].update({'MYSQL_PASSWORD': db_password, 'MYSQL_ROOT_PASSWORD': secrets.token_urlsafe(32)})
    # Les mises à jour de ce fork se font depuis Git, jamais depuis latest amont.
    config['services'].pop('updater', None)
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o755)
    storage = root / 'storage'
    storage.mkdir(exist_ok=True)
    os.chmod(storage, 0o755)
    if updating:
        backup = root / ('compose.avant-profil-fr-' + time.strftime('%Y%m%d-%H%M%S') + '.json')
        shutil.copy2(root / 'compose.yml', backup)
        os.chmod(backup, 0o600)
        if override.exists():
            override.rename(root / ('compose.override.avant-profil-fr-' + time.strftime('%Y%m%d-%H%M%S')))
        (root / 'compose.yml').unlink()
    private_json(root / 'compose.yml', config)


def kolibri_content(root):
    state = root / 'storage/kolibri-gen2'
    state.mkdir(parents=True, exist_ok=True)
    credentials = state / '.nomad-admin-credentials.json'
    if not credentials.exists():
        private_json(credentials, {'username': 'nomad', 'full_name': 'Administration NOMAD', 'password': secrets.token_urlsafe(24)})
    user = json.loads(credentials.read_text())
    # Commandes de gestion officielles ; mot de passe transmis sur stdin, jamais en argument.
    # Une installation déjà configurée garde ses comptes et ses réglages.
    code = '''from django.core.management import call_command
from kolibri.core.device.utils import device_provisioned
if not device_provisioned():
    call_command('provisiondevice', facility='Établissement à la maison NOMAD', preset='informal', language_id='fr-fr', superusername=USER['username'], superuserpassword=USER['password'], interactive=False, device_settings={'name':'NOMAD éducatif', 'landing_page':'sign-in', 'allow_guest_access':False})
'''
    code = 'USER = ' + repr(user) + '\n' + code
    run('docker', 'exec', '-i', 'nomad_kolibri_2', 'kolibri', 'manage', 'shell', input=code, text=True)
    manifest = json.loads((PROFILE / 'manifestes/kolibri-fr.json').read_text())
    for channel in manifest['imports']:
        run('docker', 'exec', 'nomad_kolibri_2', 'kolibri', 'manage', 'importchannel', 'network', channel['channel_id'])
        run('docker', 'exec', 'nomad_kolibri_2', 'kolibri', 'manage', 'importcontent', '--node_ids', ','.join(channel['selected_nodes']), '--fail-on-error', 'network', channel['channel_id'])


def library_content(root, host):
    zim = root / 'storage/zim'
    zim.mkdir(parents=True, exist_ok=True)
    os.chmod(zim, 0o755)
    for resource in json.loads((PROFILE / 'manifestes/zim-fr.json').read_text()):
        download(resource['url'], zim / resource['name'], resource['sha256'], resource['size_bytes'])
    fund = json.loads((PROFILE / 'manifestes/fonds-pdf-fr.json').read_text())
    output = zim / fund['filename']
    if not output.exists():
        work = root / 'storage/.fonds-pdf-build'
        for resource in fund['sources']:
            download(resource['source_url'], work / resource['archive_path'], resource['sha256'], resource['size_bytes'])
        # Une image temporaire fournit libzim sans modifier le Python de l’hôte.
        run('docker', 'build', '-f', str(PROFILE / 'fonds-pdf/Dockerfile'), '-t', 'nomad-fr-pdf-builder:4.1.0', str(REPO))
        run('docker', 'run', '--rm', '--user', str(os.getuid()) + ':' + str(os.getgid()), '-v', str(PROFILE) + ':/profile:ro', '-v', str(work) + ':/documents:ro', '-v', str(zim) + ':/output', 'nomad-fr-pdf-builder:4.1.0', '/profile/scripts/build_pdf.py', '/profile', '/documents', '/output/' + fund['filename'])
    api('zim/rescan-library', {}, 'POST')
    # Éviter les doublons lors d’une reprise.
    services = api('system/services')
    if isinstance(services, dict): services = services.get('services', services.get('data', []))
    url = 'http://' + host + ':8090/content/' + output.stem + '/index.html'
    existing = next((x for x in services if x.get('is_link_tile') and x.get('friendly_name') == 'Fonds PDF français'), None)
    if existing:
        api('system/services/custom-url', {'service_name': existing['service_name'], 'custom_url': url}, 'PUT')
    else:
        api('system/services/links', {'friendly_name': 'Fonds PDF français', 'url': url, 'description': '15 PDF hors ligne : crises, autonomie, santé, jardinage et radio.', 'icon': 'IconFileDescription', 'link_color': 'green'}, 'POST')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installation', type=Path, default=Path('/opt/project-nomad'))
    parser.add_argument('--hote', default='localhost', help='Adresse IP ou nom DNS de cette machine')
    parser.add_argument('--mise-a-jour', action='store_true', help='Reconstruire l’application depuis le fork en gardant les données')
    parser.add_argument('--reprendre-contenus', action='store_true', help='Reprendre uniquement les téléchargements et imports')
    parser.add_argument('--plan', action='store_true', help='Afficher le profil sans rien modifier')
    args = parser.parse_args()
    if args.plan:
        for file in ['zim-fr.json', 'fonds-pdf-fr.json', 'kolibri-fr.json']:
            print(file, '->', PROFILE / 'manifestes' / file)
        print('Installation neuve : environ 30 Go de contenus français et 20 Go de marge pour la compilation et Docker.')
        print('Pour recopier également toutes les cartes, les archives anglaises et les comptes, utiliser migration.py.')
        return
    if os.geteuid() != 0: parser.error('Exécutez dans votre terminal avec sudo.')
    os.umask(0o077)
    if any(x in args.hote for x in ['/', ':', ' ', '\n']): parser.error('--hote attend une IP IPv4 ou un nom DNS, sans port ni protocole.')
    root = args.installation.resolve()
    if not args.reprendre_contenus:
        exists = (root / 'compose.yml').exists()
        if exists != args.mise_a_jour:
            parser.error('Destination déjà installée : utiliser --mise-a-jour ; une mise à jour exige une installation existante.')
        if not exists and root.exists() and any(root.iterdir()): parser.error('La destination doit être vide pour une installation neuve.')
        image = build_image()
        configure_compose(root, image, args.hote, args.mise_a_jour)
        prepare_maps(root)
        run('docker', 'compose', '--project-directory', str(root), 'up', '-d')
        wait_admin()
        if args.mise_a_jour:
            print('Application française mise à jour ; données et comptes conservés.')
            return
    for name in ['nomad_kiwix_server', 'nomad_kolibri_2', 'nomad_homebox']:
        install_app(name)
    library_content(root, args.hote)
    kolibri_content(root)
    print('Installation et contenus français prêts : http://' + args.hote + ':8080')
    print('Identifiants Kolibri dans le fichier privé storage/kolibri-gen2/.nomad-admin-credentials.json')


if __name__ == '__main__': main()
