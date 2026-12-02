#!/usr/bin/env python3
"""Contrôler des rues, bâtiments et sentiers dans l’archive nationale produite."""
import argparse
import gzip
import json
import math
import mmap
from pathlib import Path

import mapbox_vector_tile
from pmtiles.reader import Reader
from pmtiles.tile import Compression

from install_detailed_maps import EXPECTED

CITIES = [
    ('Brest', 48.3904, -4.4861), ('Paris', 48.8566, 2.3522),
    ('Lille', 50.6292, 3.0573), ('Strasbourg', 48.5734, 7.7521),
    ('Lyon', 45.7640, 4.8357), ('Marseille', 43.2965, 5.3698),
    ('Nice', 43.7102, 7.2620), ('Bordeaux', 44.8378, -0.5792),
    ('Toulouse', 43.6047, 1.4442), ('Nantes', 47.2184, -1.5536),
    ('Ajaccio', 41.9192, 8.7386), ('Cayenne', 4.9372, -52.3260),
    ('Pointe-à-Pitre', 16.2412, -61.5331), ('Fort-de-France', 14.6161, -61.0588),
    ('Saint-Denis Réunion', -20.8823, 55.4504), ('Mamoudzou', -12.7806, 45.2279),
    ('Saint-Pierre-et-Miquelon', 46.7781, -56.1778),
    ('Saint-Barthélemy', 17.8962, -62.8508), ('Saint-Martin', 18.0732, -63.0822),
]
HIKES = [('Chamonix', 45.924, 6.869), ('Gavarnie', 42.732, -0.010), ('Vizzavona', 42.1281, 9.1338)]


def tile(lat, lon, zoom):
    n = 2 ** zoom
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def inspect(directory, archive=None):
    result = {'cities': {}, 'hikes': {}}
    index = json.loads((directory / 'dem-index.json').read_text())
    archive = archive or directory / 'france-detail.pmtiles'
    receipt = json.loads(archive.with_suffix('.pmtiles.json').read_text())
    with archive.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
        reader = Reader(lambda offset, length: mapping[offset:offset + length])
        header = reader.header()
        metadata = reader.metadata()
        counts = {layer['layer']: layer['count'] for layer in metadata.get('tilestats', {}).get('layers', [])}
        if receipt.get('assembly') == 'lossless-partitioned':
            valid_counts = metadata.get('nomad:source_features') == EXPECTED
            valid_counts = valid_counts and receipt['output_tiles'] == header['addressed_tiles_count']
            valid_counts = valid_counts and {layer['id'] for layer in metadata['vector_layers']} == set(EXPECTED)
        else:
            valid_counts = all(counts.get(name, 0) >= count for name, count in EXPECTED.items()) if receipt.get('assembly') == 'partitioned' else counts == EXPECTED
        if receipt['features'] != EXPECTED or not valid_counts or (header['min_zoom'], header['max_zoom']) != (14, 16):
            raise ValueError('Métadonnées nationales incorrectes : ' + str(counts))
        result['features'] = receipt['features']
        result['encoded_features'] = counts or None
        def features(x, y):
            data = reader.get(16, x, y)
            if not data:
                return {}
            if header['tile_compression'] == Compression.GZIP:
                data = gzip.decompress(data)
            return mapbox_vector_tile.decode(data)
        for name, lat, lon in CITIES:
            x, y = tile(lat, lon, 16)
            layers = features(x, y)
            counts = {layer: len(layers.get(layer, {}).get('features', [])) for layer in ['buildings', 'roads']}
            if not all(counts.values()):
                raise ValueError('Rues ou bâtiments absents : ' + name + ' ' + str(counts))
            dx, dy = tile(lat, lon, 14)
            intervals = index.get(f'14/{dx}', [])
            if not any(start <= dy <= end for start, end in zip(intervals[::2], intervals[1::2])):
                raise ValueError('Relief détaillé absent : ' + name)
            result['cities'][name] = counts
            print(name + ' : rues, bâtiments et relief détaillé contrôlés', flush=True)
        for name, lat, lon in HIKES:
            x, y = tile(lat, lon, 16)
            paths = 0
            for dx in [-1, 0, 1]:
                for dy in [-1, 0, 1]:
                    for feature in features(x + dx, y + dy).get('roads', {}).get('features', []):
                        if feature['properties'].get('nature') in ['Sentier', 'Chemin', 'Escalier']:
                            paths += 1
            if not paths:
                raise ValueError('Sentiers IGN absents : ' + name)
            result['hikes'][name] = {'path_features_in_sample': paths}
            print(name + ' : sentiers IGN contrôlés', flush=True)
    (directory / 'verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    inspect(args.directory, args.archive)


if __name__ == '__main__':
    main()
