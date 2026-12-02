#!/usr/bin/env python3
"""Préparer les données nationales de détail cartographique hors ligne."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import time
import urllib.request

PROFILE = Path(__file__).resolve().parents[1]
USER_AGENT = 'Mozilla/5.0 (NOMAD offline map preparation)'


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def verify_parquet(path, expected_size):
    if path.stat().st_size != expected_size:
        raise ValueError('Taille incorrecte : ' + path.name)
    with path.open('rb') as stream:
        start = stream.read(4)
        stream.seek(-4, 2)
        end = stream.read(4)
    if start != b'PAR1' or end != b'PAR1':
        raise ValueError('Fichier Parquet incomplet : ' + path.name)


def finish_download(resource, path, partial, validator):
    verify_parquet(partial, resource['size_bytes'])
    receipt = path.with_suffix(path.suffix + '.download.json')
    receipt.write_text(json.dumps({**resource, 'validator': validator, 'sha256': sha256(partial)}, indent=2))
    partial.replace(path)
    print('Téléchargé et vérifié : ' + path.name, flush=True)


def download(resource, directory):
    path = directory / resource['name']
    receipt = path.with_suffix(path.suffix + '.download.json')
    if path.exists():
        verify_parquet(path, resource['size_bytes'])
        previous = json.loads(receipt.read_text())
        if previous['url'] != resource['url'] or previous['sha256'] != sha256(path):
            raise ValueError('Une donnée existante diffère du téléchargement vérifié : ' + path.name)
        print('Déjà vérifié : ' + path.name, flush=True)
        return
    partial = path.with_suffix(path.suffix + '.part')
    checkpoint = partial.with_suffix(partial.suffix + '.json')
    offset = partial.stat().st_size if partial.exists() else 0
    previous = {}
    if offset:
        previous = json.loads(checkpoint.read_text())
        if previous['url'] != resource['url'] or previous['size_bytes'] != resource['size_bytes']:
            raise ValueError('Le téléchargement partiel appartient à une autre édition : ' + path.name)
        if offset == resource['size_bytes']:
            finish_download(resource, path, partial, previous.get('validator'))
            return
    # Les lots IGN ont une URL d’édition immuable, mais ne fournissent pas toujours d’ETag.
    # Dans ce cas, vérifier le raccord des octets déjà reçus avant de reprendre.
    request_offset = max(0, offset - 65536) if offset and not previous.get('validator') else offset
    headers = {'User-Agent': USER_AGENT, 'Range': 'bytes=' + str(request_offset) + '-'}
    if previous.get('validator'):
        headers['If-Range'] = previous['validator']
    if shutil.disk_usage(directory).free < resource['size_bytes'] - offset + 40 * 2**30:
        raise ValueError('Espace libre insuffisant pour préparer les cartes.')
    with urllib.request.urlopen(urllib.request.Request(resource['url'], headers=headers), timeout=120) as response:
        content_range = response.headers.get('Content-Range', '')
        if response.status == 206:
            expected_prefix = 'bytes ' + str(request_offset) + '-'
            if not content_range.startswith(expected_prefix) or content_range.rsplit('/', 1)[-1] != str(resource['size_bytes']):
                raise ValueError('Plage de téléchargement incorrecte : ' + path.name)
        elif response.status != 200 or offset:
            raise ValueError('Le serveur ne permet pas de reprendre cette édition : ' + path.name)
        validator = response.headers.get('ETag') or response.headers.get('Last-Modified')
        if previous.get('validator') and validator != previous['validator']:
            raise ValueError('La source a changé pendant le téléchargement : ' + path.name)
        if request_offset < offset:
            overlap = response.read(offset - request_offset)
            with partial.open('rb') as existing:
                existing.seek(request_offset)
                if existing.read(len(overlap)) != overlap or len(overlap) != offset - request_offset:
                    raise ValueError('Le raccord du téléchargement a changé : ' + path.name)
        checkpoint.write_text(json.dumps({**resource, 'validator': validator}))
        last_report = time.monotonic()
        with partial.open('ab') as output:
            while block := response.read(4 * 1024 * 1024):
                output.write(block)
                offset += len(block)
                if offset > resource['size_bytes']:
                    raise ValueError('Le serveur a dépassé la taille annoncée : ' + path.name)
                if time.monotonic() - last_report >= 30:
                    print(path.name + ' : %.2f / %.2f Go' % (offset / 1e9, resource['size_bytes'] / 1e9), flush=True)
                    last_report = time.monotonic()
    finish_download(resource, path, partial, validator)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    directory = args.directory.resolve() / 'sources'
    directory.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((PROFILE / 'manifestes/france-detail.json').read_text())
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(download, resource, directory) for resource in manifest['downloads']]
        for future in futures:
            future.result()


if __name__ == '__main__':
    main()
