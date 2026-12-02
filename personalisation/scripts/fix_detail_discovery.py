#!/usr/bin/env python3
"""Séparer l’archive IGN de la découverte automatique des fonds Protomaps."""
import json
import os
import shutil
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from install_detailed_maps import atomic_json, digest


def fix(target, stage):
    if os.geteuid() != 0:
        raise PermissionError('Lancer dans un terminal indépendant avec sudo.')
    old = target / 'detail/france-detail.pmtiles'
    new = target / 'detail/france-detail.bin'
    profile_path = target / 'detail-profile.json'
    installed_path = target / 'detail/installed.json'
    manifest_path = stage / 'upgrade-manifest.json'
    if not old.exists():
        if new.exists() and json.loads(profile_path.read_text())['vector_url'].endswith('/france-detail.bin'):
            print('Correction déjà appliquée.'); return
        raise FileNotFoundError('Archive IGN installée introuvable.')
    if new.exists():
        raise FileExistsError(new)
    manifest = json.loads(installed_path.read_text())
    if old.stat().st_size != manifest['archive']['size_bytes']:
        raise ValueError('Taille de l’archive incorrecte.')
    paths = [profile_path, installed_path, manifest_path, stage / 'detail-profile.json', stage / 'upgrade-assets/detail-profile.json']
    original = {p: p.read_bytes() for p in paths}
    backup = target.parent / ('france-topo-discovery-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    backup.mkdir()
    for i, (p, data) in enumerate(original.items()):
        (backup / str(i)).write_bytes(data)
    atomic_json(backup / 'files.json', [str(p) for p in paths])
    try:
        old.rename(new)
        profile = json.loads(original[profile_path]); profile['vector_url'] = '/france-topo/detail/france-detail.bin'
        for p in [profile_path, stage / 'detail-profile.json', stage / 'upgrade-assets/detail-profile.json']:
            atomic_json(p, profile)
        manifest['assets']['detail-profile.json']['sha256'] = digest(profile_path)
        for p in [installed_path, manifest_path]: atomic_json(p, manifest)
        request = urllib.request.Request('http://127.0.0.1:8080/france-topo/detail/france-detail.bin', headers={'Range':'bytes=0-126'})
        with urllib.request.urlopen(request, timeout=30) as r:
            data = r.read(128)
            if r.status != 206 or len(data) != 127 or data[:7] != b'PMTiles': raise ValueError('Archive inaccessible.')
        with urllib.request.urlopen('http://127.0.0.1:8080/api/maps/styles', timeout=30) as r:
            if 'france-detail' in json.load(r)['sources']: raise ValueError('Archive encore détectée comme fond classique.')
        atomic_json(Path('/var/tmp/nomad-map-discovery-fix.json'), {'state':'complete','backup':str(backup)})
        print('Correction appliquée et vérifiée. Recharge la carte dans Nomad.')
    except BaseException:
        if new.exists(): new.rename(old)
        for p, data in original.items(): p.write_bytes(data)
        raise


if __name__ == '__main__':
    import sys
    fix(Path('/opt/project-nomad/storage/maps/france-topo'), Path(sys.argv[1]))
