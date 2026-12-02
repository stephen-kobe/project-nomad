#!/usr/bin/env python3
"""Assembler des partitions uniques de la BD TOPO avec une mémoire bornée."""
import argparse
import json
import mmap
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from pmtiles.reader import Reader
from pmtiles.tile import TileType
from install_detailed_maps import EXPECTED
from prepare_detailed_maps import sha256
from build_detailed_maps import partition_columns, sql_string


def make_plan(directory):
    import duckdb
    connection = duckdb.connect()
    connection.execute('LOAD spatial')
    connection.execute("SET memory_limit='512MB'")
    connection.execute('SET threads=1')
    px, py = partition_columns(8)
    parts = {}
    for filename, layer in [('batiment.parquet', 'buildings'), ('troncon_de_route.parquet', 'roads')]:
        rows = connection.execute(f'''SELECT {px} x, {py} y, count(*)
            FROM read_parquet({sql_string(directory / 'sources' / filename)})
            WHERE geom IS NOT NULL AND etat_de_l_objet IS DISTINCT FROM 'En projet'
            GROUP BY 1, 2''').fetchall()
        for x, y, count in rows:
            if x is None or y is None:
                raise ValueError('Objet sans emprise géographique.')
            parts.setdefault((x, y), {'buildings': 0, 'roads': 0})[layer] = count
    connection.close()
    plan = [{'partition': [8, x, y], 'features': counts}
            for (x, y), counts in sorted(parts.items(), key=lambda item: -sum(item[1].values()))]
    (directory / 'partition-plan-z8.json').write_text(json.dumps(plan, indent=2))
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--tippecanoe', required=True, type=Path)
    parser.add_argument('--tile-join', required=True, type=Path)
    parser.add_argument('--jobs', type=int, default=5, choices=range(1, 6))
    args = parser.parse_args()
    directory = args.directory.resolve()
    plan_file = directory / 'partition-plan-z8.json'
    plan = json.loads(plan_file.read_text()) if plan_file.exists() else make_plan(directory)
    if len({tuple(item['partition']) for item in plan}) != len(plan):
        raise ValueError('Partition répétée.')
    for layer, expected in EXPECTED.items():
        if sum(item['features'][layer] for item in plan) != expected:
            raise ValueError('Le plan ne contient pas tous les objets nationaux.')
    queue = list(plan)
    running = {}
    complete = []
    output = directory / 'france-detail.pmtiles'
    builder = Path(__file__).with_name('build_detailed_maps.py')
    part_directory = directory / 'partitions'
    part_directory.mkdir(exist_ok=True)

    def validate(item, archive):
        receipt = json.loads(archive.with_suffix('.pmtiles.json').read_text())
        if receipt['partition'] != item['partition'] or receipt['features'] != item['features'] or receipt['bbox'] is not None:
            raise ValueError('Partition incomplète : ' + archive.name)
        if archive.stat().st_size != receipt['size_bytes'] or sha256(archive) != receipt['sha256']:
            raise ValueError('Archive différente de sa référence : ' + archive.name)
        return {'archive': str(archive), **receipt}

    try:
        while queue or running:
            if output.exists():
                print('L’archive nationale est déjà prête ; arrêt des travaux supplémentaires.', flush=True)
                return
            while queue and len(running) < args.jobs:
                item = queue.pop(0)
                partition = '/'.join(map(str, item['partition']))
                archive = part_directory / (partition.replace('/', '-') + '.pmtiles')
                if archive.exists():
                    complete.append(validate(item, archive))
                    continue
                command = [sys.executable, '-u', str(builder), str(directory), '--tippecanoe', str(args.tippecanoe),
                           '--partition=' + partition, '--output', str(archive), '--threads=1', '--memory-limit=512MB']
                with archive.with_suffix('.process.log').open('w') as log:
                    process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                running[process.pid] = (process, item, archive)
                print('Zone démarrée : ' + partition, flush=True)
            for pid, (process, item, archive) in list(running.items()):
                code = process.poll()
                if code is None:
                    continue
                del running[pid]
                if code:
                    raise RuntimeError('Échec de la zone ' + archive.name + ' : consulter son fichier process.log')
                complete.append(validate(item, archive))
                print(f'Zones contrôlées : {len(complete)}/{len(plan)}', flush=True)
                (directory / 'partitions-progress.json').write_text(json.dumps({
                    'complete': len(complete), 'total': len(plan),
                    'features': {layer: sum(part['features'][layer] for part in complete) for layer in EXPECTED},
                }))
            time.sleep(2)
        for layer, expected in EXPECTED.items():
            if sum(item['features'][layer] for item in complete) != expected:
                raise ValueError('Objets manquants après la conversion des zones.')
        sources = complete[0]['sources']
        if any(part['sources'] != sources for part in complete):
            raise ValueError('Les zones n’utilisent pas la même édition IGN.')
        merged = directory / 'france-detail-partitioned.pmtiles'
        command = [str(args.tile_join), '-f', '-pk', '-o', str(merged), *[part['archive'] for part in complete]]
        print('Assemblage final des zones…', flush=True)
        with (directory / 'partition-join.log').open('w') as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True,
                           env={**os.environ, 'TIPPECANOE_MAX_THREADS': '4'})
        with merged.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
            reader = Reader(lambda offset, length: mapping[offset:offset + length])
            header, metadata = reader.header(), reader.metadata()
        encoded = {layer['layer']: layer['count'] for layer in metadata['tilestats']['layers']}
        if header['tile_type'] != TileType.MVT or (header['min_zoom'], header['max_zoom']) != (14, 16):
            raise ValueError('Format de la carte assemblée incorrect.')
        if set(encoded) != set(EXPECTED) or any(encoded[name] < count for name, count in EXPECTED.items()):
            raise ValueError('L’assemblage a perdu des objets.')
        receipt = {'sources': sources, 'bbox': None, 'partition': None, 'assembly': 'partitioned',
                   'features': EXPECTED, 'encoded_features': encoded, 'min_zoom': 14, 'max_zoom': 16,
                   'size_bytes': merged.stat().st_size, 'sha256': sha256(merged),
                   'partitions': [{'partition': part['partition'], 'sha256': part['sha256'], 'features': part['features']} for part in complete]}
        merged.with_suffix('.pmtiles.json').write_text(json.dumps(receipt, indent=2))
        print('Archive par zones assemblée et contrôlée : ' + str(merged), flush=True)
    finally:
        for process, _, _ in running.values():
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
        for process, _, _ in running.values():
            process.wait()


if __name__ == '__main__':
    main()
