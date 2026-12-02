#!/usr/bin/env python3
"""Convertir la BD TOPO nationale en archive vectorielle hors ligne."""
import argparse
import fcntl
import json
import math
import mmap
import os
from pathlib import Path
import subprocess

import duckdb
from pmtiles.reader import Reader
from pmtiles.tile import TileType

from prepare_detailed_maps import sha256


def sql_string(value):
    return "'" + str(value).replace("'", "''") + "'"


def partition_columns(zoom):
    n = 2 ** zoom
    return (f'floor((bbox.xmin + bbox.xmax + 360) / 720 * {n})::INTEGER',
            f'floor((1 - asinh(tan(radians((bbox.ymin + bbox.ymax) / 2))) / pi()) / 2 * {n})::INTEGER')


def feature_query(path, layer, properties, bbox, partition=None):
    condition = "geom IS NOT NULL AND etat_de_l_objet IS DISTINCT FROM 'En projet'"
    if bbox:
        west, south, east, north = bbox
        condition += f' AND bbox.xmin <= {east} AND bbox.xmax >= {west} AND bbox.ymin <= {north} AND bbox.ymax >= {south}'
    if partition:
        z, x, y = partition
        n = 2 ** z
        west, east = x / n * 360 - 180, (x + 1) / n * 360 - 180
        north = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
        south = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n))))
        # Ce filtre supplémentaire permet d’exploiter les statistiques GeoParquet.
        condition += f' AND bbox.xmin <= {east} AND bbox.xmax >= {west} AND bbox.ymin <= {north} AND bbox.ymax >= {south}'
        px, py = partition_columns(z)
        condition += f' AND ({px}) = {x} AND ({py}) = {y}'
    source = f'read_parquet({sql_string(path)}) WHERE {condition}'
    query = f'''SELECT 'Feature' AS type, fid AS id,
        ST_AsGeoJSON(ST_Force2D(geom))::JSON AS geometry,
        {properties} AS properties,
        json_object('layer', {sql_string(layer)}) AS tippecanoe
        FROM {source}'''
    return query, source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--tippecanoe', required=True, type=Path)
    parser.add_argument('--bbox', help='Emprise limitée pour une prévisualisation : ouest,sud,est,nord')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--partition', help='Affectation unique des objets par centre d’emprise : z/x/y')
    parser.add_argument('--threads', type=int, default=4, choices=range(1, 5))
    parser.add_argument('--memory-limit', default='3GB')
    args = parser.parse_args()
    directory = args.directory.resolve()
    bbox = [float(x) for x in args.bbox.split(',')] if args.bbox else None
    partition = [int(x) for x in args.partition.split('/')] if args.partition else None
    if partition and (len(partition) != 3 or not 0 <= partition[0] <= 20 or
                      not all(0 <= n < 2**partition[0] for n in partition[1:]) or not args.output):
        parser.error('Partition incorrecte ; préciser aussi son fichier de sortie.')
    if bbox and (len(bbox) != 4 or not (-180 <= bbox[0] < bbox[2] <= 180 and -90 <= bbox[1] < bbox[3] <= 90)):
        parser.error('Emprise géographique incorrecte.')
    output = args.output.resolve() if args.output else directory / 'france-detail.pmtiles'
    lock = output.with_suffix('.pmtiles.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | (0 if partition else fcntl.LOCK_NB))
    if output.exists():
        receipt_path = output.with_suffix('.pmtiles.json')
        if partition and receipt_path.exists():
            previous = json.loads(receipt_path.read_text())
            source_hashes = {name: json.loads((directory / 'sources' / name).with_suffix('.parquet.download.json').read_text())['sha256']
                             for name in ['batiment.parquet', 'troncon_de_route.parquet']}
            if (previous.get('partition') == partition and previous.get('bbox') == bbox
                    and previous['sources'] == source_hashes and previous['sha256'] == sha256(output)):
                print('Partition déjà vérifiée : ' + str(output), flush=True)
                lock.close()
                return
        raise FileExistsError('Archive déjà présente : ' + str(output))
    temporary = directory / ('build-' + output.stem if partition else 'build-preview' if bbox else 'build-national')
    temporary.mkdir(exist_ok=True)
    connection = duckdb.connect()
    connection.execute('LOAD spatial')
    connection.execute('SET memory_limit=' + sql_string(args.memory_limit))
    connection.execute('SET threads=' + str(min(2, args.threads)))
    # L’ordre des objets n’a pas de signification cartographique ; éviter sa mise en tampon.
    connection.execute('SET preserve_insertion_order=false')
    connection.execute('SET temp_directory=' + sql_string(temporary / 'duckdb'))
    building_properties = "json_object('nature', nature, 'usage', usage_1, 'height', hauteur, 'state', etat_de_l_objet)"
    road_properties = '''json_object(
        'nature', nature, 'importance', coalesce(try_cast(importance AS INTEGER), 6),
        'name', coalesce(nullif(nom_voie_ban_gauche, ''), nullif(nom_voie_ban_droite, ''),
                         nullif(cpx_toponyme_route_nommee, ''), nullif(nom_collaboratif_gauche, ''),
                         nullif(nom_collaboratif_droite, '')),
        'number', cpx_numero, 'pedestrian', acces_pieton, 'private', prive,
        'position', position_par_rapport_au_sol, 'state', etat_de_l_objet)'''
    queries = []
    expected = {}
    sources = {}
    for name, layer, properties in [
        ('batiment.parquet', 'buildings', building_properties),
        ('troncon_de_route.parquet', 'roads', road_properties),
    ]:
        path = directory / 'sources' / name
        receipt = json.loads(path.with_suffix('.parquet.download.json').read_text())
        sources[name] = receipt['sha256']
        query, source = feature_query(path, layer, properties, bbox, partition)
        expected[layer] = connection.execute('SELECT count(*) FROM ' + source).fetchone()[0]
        queries.append(query)
    print('Objets à convertir : ' + json.dumps(expected), flush=True)
    partial = output.with_name(output.stem + '.partial.pmtiles')
    command = [
        str(args.tippecanoe), '--force', '--output=' + str(partial),
        '--minimum-zoom=14', '--maximum-zoom=16',
        '--read-parallel',
        '--no-feature-limit', '--no-tile-size-limit',
        '--no-tiny-polygon-reduction', '--no-line-simplification',
        '--name=France — rues et bâtiments IGN',
        '--attribution=© IGN — BD TOPO 2026-09 — Licence Ouverte 2.0',
        '--temporary-directory=' + str(temporary),
    ]
    log_path = output.with_suffix('.pmtiles.log')
    with log_path.open('w') as log:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                                   env={**os.environ, 'TIPPECANOE_MAX_THREADS': str(args.threads)})
        try:
            for query in queries:
                connection.execute('COPY (' + query + ') TO ' + sql_string('/dev/fd/' + str(process.stdin.fileno())) + ' (FORMAT JSON, ARRAY false)')
        except BaseException:
            process.stdin.close()
            process.terminate()
            process.wait()
            raise
        process.stdin.close()
        connection.close()
        code = process.wait()
    if code:
        raise RuntimeError('Conversion interrompue ; consulter ' + str(log_path))
    with partial.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
        reader = Reader(lambda offset, length: mapping[offset:offset + length])
        header = reader.header()
        metadata = reader.metadata()
    layers = {x['id'] for x in metadata['vector_layers']}
    counts = {name: 0 for name in expected}
    counts.update({x['layer']: x['count'] for x in metadata['tilestats']['layers']})
    if header['tile_type'] != TileType.MVT or layers != {name for name, count in expected.items() if count}:
        raise ValueError('Les couches vectorielles produites sont incorrectes.')
    if header['min_zoom'] != 14 or header['max_zoom'] != 16 or counts != expected:
        raise ValueError('Le nombre d’objets convertis ou les niveaux de zoom diffèrent de la source : ' + str(counts))
    receipt = {'sources': sources, 'bbox': bbox, 'partition': partition, 'features': expected, 'min_zoom': 14, 'max_zoom': 16,
               'size_bytes': partial.stat().st_size, 'sha256': sha256(partial)}
    output.with_suffix('.pmtiles.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    partial.replace(output)
    print('Archive détaillée préparée : ' + str(output), flush=True)
    lock.close()


if __name__ == '__main__':
    main()
