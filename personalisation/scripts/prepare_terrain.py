#!/usr/bin/env python3
"""Extraire le relief national Mapterhorn en tuiles locales Terrarium."""
import argparse
import fcntl
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import io
import json
import mmap
from pathlib import Path
import shutil
import subprocess
import time

from PIL import Image
from pmtiles.reader import Reader, all_tiles
from pmtiles.tile import Compression, TileType

from prepare_detailed_maps import sha256


def prepare_archive(item, directory, region, executable):
    archives = directory / 'terrain-archives'
    archives.mkdir(exist_ok=True)
    archive = archives / item['name']
    receipt = archive.with_suffix('.pmtiles.json')
    if archive.exists() and receipt.exists():
        previous = json.loads(receipt.read_text())
        if previous['source_md5'] != item['md5sum'] or previous['sha256'] != sha256(archive):
            raise ValueError('Archive locale différente de sa référence : ' + archive.name)
        print('Archive vérifiée : ' + archive.name, flush=True)
        return archive
    partial = archive.with_suffix('.pmtiles.part')
    if shutil.disk_usage(directory).free < item['estimated_bytes'] * 2 + 40 * 2**30:
        raise ValueError('Espace libre insuffisant pour le relief.')
    log = archives / (item['name'] + '.log')
    for attempt in range(3):
        with log.open('w') as output:
            result = subprocess.run([
                str(executable), 'extract', item['url'], str(partial),
                '--region=' + str(region), '--minzoom=13', '--maxzoom=14',
                '--download-threads=2',
            ], stdout=output, stderr=subprocess.STDOUT)
        if result.returncode == 0:
            break
        if attempt == 2:
            raise RuntimeError('Extraction interrompue : consulter ' + str(log))
        time.sleep(5)
    with partial.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
        header = Reader(lambda offset, length: mapping[offset:offset + length]).header()
        if header['tile_type'] != TileType.WEBP or header['tile_compression'] != Compression.NONE:
            raise ValueError('Format de relief inattendu : ' + archive.name)
        if header['min_zoom'] < 13 or header['max_zoom'] > 14:
            raise ValueError('Niveaux de relief incorrects : ' + archive.name)
    receipt.write_text(json.dumps({
        'url': item['url'], 'source_md5': item['md5sum'],
        'sha256': sha256(partial), 'size_bytes': partial.stat().st_size,
        'addressed_tiles': header['addressed_tiles_count'],
        'min_zoom': header['min_zoom'], 'max_zoom': header['max_zoom'],
    }, indent=2))
    partial.replace(archive)
    print('Relief téléchargé : ' + archive.name, flush=True)
    return archive


def unpack_archive(archive, directory):
    output = directory / 'dem'
    output.mkdir(exist_ok=True)
    marker = archive.with_suffix('.tiles.json')
    count = 0
    size = 0
    digest = hashlib.sha256()
    with archive.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
        get_bytes = lambda offset, length: mapping[offset:offset + length]
        header = Reader(get_bytes).header()
        for (z, x, y), data in all_tiles(get_bytes):
            if z not in [13, 14] or not (0 <= x < 2**z and 0 <= y < 2**z):
                raise ValueError('Coordonnées de relief invalides.')
            with Image.open(io.BytesIO(data)) as image:
                if image.size != (512, 512) or image.format != 'WEBP':
                    raise ValueError('Tuile de relief invalide.')
            path = output / str(z) / str(x) / (str(y) + '.webp')
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                if path.read_bytes() != data:
                    raise ValueError('Une tuile déjà extraite diffère : ' + str(path))
            else:
                partial = path.with_suffix('.webp.part')
                partial.write_bytes(data)
                partial.replace(path)
            digest.update(f'{z}/{x}/{y}\n'.encode() + hashlib.sha256(data).digest())
            count += 1
            size += len(data)
    if count != header['addressed_tiles_count']:
        raise ValueError('Nombre de tuiles incorrect : ' + archive.name)
    marker.write_text(json.dumps({'tiles': count, 'bytes': size, 'sha256': digest.hexdigest()}, indent=2))
    print('Relief extrait et contrôlé : ' + archive.name + ' (' + str(count) + ' tuiles)', flush=True)
    return {'archive': archive.name, 'tiles': count, 'bytes': size, 'sha256': digest.hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--pmtiles', required=True, type=Path)
    parser.add_argument('--catalog', type=Path)
    args = parser.parse_args()
    directory = args.directory.resolve()
    lock = (directory / 'terrain.prepare.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    items = json.loads((args.catalog or directory / 'terrain-estimates.json').read_text())
    region = directory / 'terrain-region.geojson'
    ready = directory / 'terrain-ready.json'
    results = json.loads(ready.read_text()) if ready.exists() else []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(prepare_archive, item, directory, region, args.pmtiles) for item in items]
        for future in as_completed(futures):
            archive = future.result()
            result = unpack_archive(archive, directory)
            results = [previous for previous in results if previous['archive'] != archive.name]
            results.append(result)
            temporary = ready.with_suffix('.json.part')
            temporary.write_text(json.dumps(results, indent=2))
            temporary.replace(ready)
    print('Relief national préparé : ' + str(sum(x['tiles'] for x in results)) + ' tuiles', flush=True)
    lock.close()


if __name__ == '__main__':
    main()
