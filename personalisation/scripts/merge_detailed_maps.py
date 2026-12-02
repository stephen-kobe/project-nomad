#!/usr/bin/env python3
"""Réunir les tuiles sans réencoder celles qui proviennent d’une seule zone."""
import argparse
from contextlib import ExitStack
import copy
import gzip
import hashlib
import heapq
import json
import mmap
from pathlib import Path
import shutil
import tempfile
import time

from mapbox_vector_tile.Mapbox import vector_tile_pb2
from pmtiles.reader import Reader, all_tiles
from pmtiles.tile import Compression, Entry, TileType, zxy_to_tileid
from pmtiles.writer import Writer, finalize_header

from install_detailed_maps import EXPECTED
from prepare_detailed_maps import sha256


def merge_overlapping_tiles(payloads):
    result = vector_tile_pb2.tile()
    layers = {}
    counts = {}
    for payload in payloads:
        source = vector_tile_pb2.tile()
        source.ParseFromString(gzip.decompress(payload))
        for layer in source.layers:
            if layer.name not in layers:
                output = result.layers.add()
                output.CopyFrom(layer)
                output.ClearField('keys')
                output.ClearField('values')
                output.ClearField('features')
                layers[layer.name] = (output, {}, {})
                counts[layer.name] = 0
            output, keys, values = layers[layer.name]
            if output.extent != layer.extent or output.version != layer.version:
                raise ValueError('Échelles vectorielles incompatibles.')
            key_map = []
            for key in layer.keys:
                if key not in keys:
                    keys[key] = len(output.keys)
                    output.keys.append(key)
                key_map.append(keys[key])
            value_map = []
            for value in layer.values:
                encoded = value.SerializeToString(deterministic=True)
                if encoded not in values:
                    values[encoded] = len(output.values)
                    output.values.add().CopyFrom(value)
                value_map.append(values[encoded])
            for feature in layer.features:
                if len(feature.tags) % 2:
                    raise ValueError('Attributs vectoriels incomplets.')
                target = output.features.add()
                target.CopyFrom(feature)
                target.ClearField('tags')
                for key, value in zip(feature.tags[::2], feature.tags[1::2]):
                    target.tags.extend([key_map[key], value_map[value]])
                counts[layer.name] += 1
    if any(len(layer.features) != counts[layer.name] for layer in result.layers):
        raise ValueError('Objets manquants dans une tuile réunie.')
    return gzip.compress(result.SerializeToString(), mtime=0)


class ExactWriter(Writer):
    """Éviter une déduplication reposant uniquement sur un hash de 64 bits."""
    def __init__(self, stream, temporary_directory=None):
        super().__init__(stream)
        if temporary_directory is not None:
            self.tile_f.close()
            self.tile_f = tempfile.TemporaryFile(dir=temporary_directory)

    def write_tile(self, tileid, data):
        if self.tile_entries and tileid <= self.tile_entries[-1].tile_id:
            raise ValueError('Adresse de tuile répétée ou hors ordre.')
        self.tile_f.write(data)
        self.tile_entries.append(Entry(tileid, self.offset, len(data), 1))
        self.offset += len(data)
        self.addressed_tiles += 1

    def finalize(self, header, metadata):
        pieces = finalize_header(header, self.addressed_tiles, self.tile_entries,
                                 self.addressed_tiles, metadata, True, self.offset)
        for piece in pieces:
            self.f.write(piece)
        self.tile_f.seek(0)
        shutil.copyfileobj(self.tile_f, self.f)
        self.tile_f.close()


def merge(directory):
    plan = json.loads((directory / 'partition-plan-z8.json').read_text())
    if len({tuple(item['partition']) for item in plan}) != len(plan):
        raise ValueError('Partition répétée.')
    if any(sum(item['features'][layer] for item in plan) != count for layer, count in EXPECTED.items()):
        raise ValueError('Plan national incomplet.')
    output = directory / 'france-detail-fast.pmtiles'
    partial = directory / 'france-detail-fast.partial.pmtiles'
    if output.exists():
        raise FileExistsError(output)
    receipts, headers, metadata_list, iterators = [], [], [], []
    with ExitStack() as stack:
        for item in plan:
            name = '-'.join(map(str, item['partition'])) + '.pmtiles'
            path = directory / 'partitions' / name
            receipt = json.loads(path.with_suffix('.pmtiles.json').read_text())
            if receipt['bbox'] is not None or receipt['partition'] != item['partition'] or receipt['features'] != item['features']:
                raise ValueError('Zone incomplète : ' + name)
            if path.stat().st_size != receipt['size_bytes'] or sha256(path) != receipt['sha256']:
                raise ValueError('Zone différente de sa référence : ' + name)
            receipts.append(receipt)
            stream = stack.enter_context(path.open('rb'))
            mapping = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
            read = lambda offset, length, mapping=mapping: mapping[offset:offset + length]
            reader = Reader(read)
            header = reader.header()
            if header['tile_type'] != TileType.MVT or header['tile_compression'] != Compression.GZIP:
                raise ValueError('Format de zone inattendu.')
            headers.append(header)
            metadata_list.append(reader.metadata())
            iterators.append(iter(all_tiles(read)))
        if any(receipt['sources'] != receipts[0]['sources'] for receipt in receipts):
            raise ValueError('Sources IGN différentes entre les zones.')
        heap = []
        last_input = [-1] * len(iterators)
        def advance(index):
            try:
                (z, x, y), payload = next(iterators[index])
            except StopIteration:
                return
            key = zxy_to_tileid(z, x, y)
            if key <= last_input[index]:
                raise ValueError('Adresses de source hors ordre.')
            last_input[index] = key
            heapq.heappush(heap, (key, index, payload))
        for index in range(len(iterators)):
            advance(index)
        copied = overlapping = input_tiles = 0
        last_report = time.monotonic()
        with partial.open('wb') as stream:
            writer = ExactWriter(stream, directory)
            while heap:
                key, index, payload = heapq.heappop(heap)
                payloads = [payload]
                advance(index)
                while heap and heap[0][0] == key:
                    _, index, payload = heapq.heappop(heap)
                    payloads.append(payload)
                    advance(index)
                input_tiles += len(payloads)
                if len(payloads) == 1:
                    data = payloads[0]
                    copied += 1
                else:
                    data = merge_overlapping_tiles(payloads)
                    overlapping += 1
                writer.write_tile(key, data)
                if time.monotonic() - last_report >= 30:
                    print(f'Tuiles réunies : {copied + overlapping} ; recopiées sans réencodage : {copied}', flush=True)
                    last_report = time.monotonic()
            if input_tiles != sum(header['addressed_tiles_count'] for header in headers):
                raise ValueError('Une adresse de source n’a pas été parcourue.')
            header = copy.copy(headers[0])
            for name in ['min_lon_e7', 'min_lat_e7']:
                header[name] = min(item[name] for item in headers)
            for name in ['max_lon_e7', 'max_lat_e7']:
                header[name] = max(item[name] for item in headers)
            header.update(center_lon_e7=25000000, center_lat_e7=468000000, center_zoom=6)
            metadata = copy.deepcopy(metadata_list[0])
            metadata.pop('tilestats', None)
            layers = {}
            for item in metadata_list:
                for layer in item['vector_layers']:
                    target = layers.setdefault(layer['id'], copy.deepcopy(layer))
                    target.setdefault('fields', {}).update(layer.get('fields', {}))
            metadata.update(vector_layers=list(layers.values()), name='France — rues et bâtiments IGN',
                            description='BD TOPO IGN, édition nationale 2026-09-15',
                            minzoom='14', maxzoom='16', center='2.5,46.8,6',
                            bounds=','.join(str(header[name] / 1e7) for name in ['min_lon_e7','min_lat_e7','max_lon_e7','max_lat_e7']),
                            generator='NOMAD — union sans réencodage des tuiles indépendantes')
            metadata['nomad:source_features'] = EXPECTED
            metadata['nomad:count_semantics'] = 'Objets source uniques, avant découpage en tuiles et niveaux de zoom'
            writer.finalize(header, metadata)
    receipt = {'sources': receipts[0]['sources'], 'bbox': None, 'partition': None,
               'assembly': 'lossless-partitioned', 'features': EXPECTED, 'min_zoom': 14, 'max_zoom': 16,
               'input_tiles': input_tiles, 'copied_tiles': copied, 'overlapping_tiles': overlapping,
               'output_tiles': copied + overlapping, 'size_bytes': partial.stat().st_size, 'sha256': sha256(partial),
               'partitions': [{'partition': item['partition'], 'sha256': item['sha256'], 'features': item['features']} for item in receipts]}
    output.with_suffix('.pmtiles.json').write_text(json.dumps(receipt, indent=2))
    partial.rename(output)
    print('Union contrôlée terminée : ' + str(output), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    merge(parser.parse_args().directory.resolve())
