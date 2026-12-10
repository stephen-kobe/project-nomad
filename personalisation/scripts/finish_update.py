#!/usr/bin/env python3
"""Compléter Ubuntu et activer les cartes historiques dans la nouvelle interface."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import migration
from update_complete import WORK, ROOT, STATUS, atomic, status, clean_new_build_cache


def diagnostics():
    runtime = WORK / 'hors-ligne'
    data = {'maintenance': json.loads(STATUS.read_text())}
    test = runtime / 'prerequis-offline/TEST-HORS-LIGNE.json'
    if test.exists():
        value = json.loads(test.read_text())
        data['test'] = {k: value[k] for k in ['state', 'error', 'installed_versions', 'baseline'] if k in value}
    log = runtime / 'installation-paquets.log'
    if log.exists():
        data['installation_log_tail'] = log.read_text(errors='replace').splitlines()[-100:]
    atomic(WORK / 'diagnostic-hors-ligne.json', data, True)


def continue_maintenance():
    signal = WORK / 'reprendre-test.json'
    main_script = Path(__file__).with_name('update_complete.py')
    for attempt in range(3):
        diagnostics()
        status('En attente de la correction vérifiée du test hors ligne')
        print('Diagnostic disponible. Laisser ce terminal ouvert : la maintenance reprendra après correction vérifiée.', flush=True)
        deadline = time.monotonic() + 1800
        while not signal.exists():
            if time.monotonic() > deadline:
                raise TimeoutError('Aucune correction reçue dans les 30 minutes ; relancer cette même commande.')
            time.sleep(3)
        import hashlib
        value = json.loads(signal.read_text())
        signal.unlink()
        if value.get('action') != 'reprendre-test-et-sauvegarde' or value.get('main_sha256') != hashlib.sha256(main_script.read_bytes()).hexdigest():
            raise RuntimeError('Le signal de reprise ne correspond pas au programme vérifié.')
        clean_new_build_cache()
        if subprocess.run([sys.executable, str(main_script)]).returncode == 0:
            return
    raise RuntimeError('La maintenance nécessite un diagnostic complémentaire après trois reprises.')


def main():
    if os.geteuid() != 0:
        raise PermissionError('Lancer avec sudo depuis le terminal indépendant.')
    os.umask(0o077)
    owner = WORK.parent.stat()
    os.chown(WORK, owner.st_uid, owner.st_gid)
    report = {'state': 'running'}
    try:
        env = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'NEEDRESTART_MODE': 'a'}
        subprocess.run(['apt-get', '--no-remove', '--with-new-pkgs', '-o', 'DPkg::Lock::Timeout=300',
            '-o', 'Dpkg::Options::=--force-confold', '-y', 'upgrade'], env=env, check=True)
        audit = subprocess.check_output(['dpkg', '--audit'], text=True)
        if audit.strip():
            raise RuntimeError('Le contrôle des paquets signale une installation incomplète.')
        created = migration.ensure_map_readiness(ROOT)
        with urllib.request.urlopen('http://127.0.0.1:8080/france-topo/profile.json', timeout=30) as response:
            if not json.load(response).get('ready'):
                raise RuntimeError('Les couches de cartes ne sont pas activées.')
        report.update(state='complete', map_profile_created=created, map_profile_ready=True,
            ubuntu_dependency_updates_applied=True, finished_at=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
        print('Complément Ubuntu et activation des cartes terminés.')
    except BaseException as error:
        report.update(state='failed', error=str(error))
        raise
    finally:
        atomic(WORK / 'complements.json', report, True)
    continue_maintenance()


if __name__ == '__main__':
    main()
