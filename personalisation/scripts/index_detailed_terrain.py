#!/usr/bin/env python3
"""Indexer uniquement les tuiles d’altitude réellement présentes sur disque."""
from collections import defaultdict
import json
from pathlib import Path
import argparse


def terrain_index(roots):
    rows = defaultdict(set)
    count = size = 0
    for root in roots:
        for path in root.glob('*/*/*.webp'):
            z, x, y = int(path.parent.parent.name), int(path.parent.name), int(path.stem)
            if not (0 <= z <= 14 and 0 <= x < 2**z and 0 <= y < 2**z):
                raise ValueError('Coordonnées de relief incorrectes : ' + str(path))
            rows[f'{z}/{x}'].add(y)
            count += 1
            size += path.stat().st_size
    result = {}
    for key, values in rows.items():
        intervals = []
        for value in sorted(values):
            if intervals and value == intervals[-1] + 1:
                intervals[-1] = value
            else:
                intervals.extend([value, value])
        result[key] = intervals
    return result, count, size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--existing', type=Path, default=Path('/opt/project-nomad/storage/maps/france-topo/dem'))
    args = parser.parse_args()
    result, count, size = terrain_index([args.existing, args.directory / 'dem'])
    (args.directory / 'dem-index.json').write_text(json.dumps(result, separators=(',', ':')))
    print(f'Index du relief : {count} tuiles, {size} octets')


if __name__ == '__main__':
    main()
