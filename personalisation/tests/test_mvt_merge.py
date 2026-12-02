import gzip
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
try:
    from merge_detailed_maps import ExactWriter, merge_overlapping_tiles
    from mapbox_vector_tile.Mapbox import vector_tile_pb2
    from pmtiles.reader import Reader
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
except ModuleNotFoundError:
    ExactWriter = None


def sample(identifier, reverse=False):
    tile = vector_tile_pb2.tile()
    layer = tile.layers.add(name='roads', version=2, extent=4096)
    keys = ['nature', 'importance', 'name']
    if reverse:
        keys.reverse()
    layer.keys.extend(keys)
    values = [('string_value', 'Sentier'), ('int_value', -3), ('string_value', 'Chemin de l’Étang')]
    if reverse:
        values.reverse()
    for key, value in values:
        setattr(layer.values.add(), key, value)
    feature = layer.features.add(id=identifier, type=2)
    feature.geometry.extend([9, 20, 40, 10, 30, 50])
    for index in range(len(keys)):
        feature.tags.extend([index, index])
    return tile


def semantic_features(tile):
    return [(layer.name, layer.version, layer.extent, feature.id, feature.type, tuple(feature.geometry),
             {layer.keys[key]: layer.values[value].SerializeToString(deterministic=True)
              for key, value in zip(feature.tags[::2], feature.tags[1::2])})
            for layer in tile.layers for feature in layer.features]


@unittest.skipIf(ExactWriter is None, 'Dépendances de préparation cartographique facultatives absentes')
class MvtMergeTests(unittest.TestCase):
    def test_overlap_preserves_geometry_ids_unicode_and_typed_attributes(self):
        first, second = sample(10), sample(20, reverse=True)
        merged = merge_overlapping_tiles([gzip.compress(first.SerializeToString()), gzip.compress(second.SerializeToString())])
        result = vector_tile_pb2.tile()
        result.ParseFromString(gzip.decompress(merged))
        self.assertEqual(semantic_features(result), semantic_features(first) + semantic_features(second))

    def test_incompatible_extents_are_rejected(self):
        first, second = sample(10), sample(20)
        second.layers[0].extent = 8192
        with self.assertRaisesRegex(ValueError, 'Échelles'):
            merge_overlapping_tiles([gzip.compress(first.SerializeToString()), gzip.compress(second.SerializeToString())])

    def test_independent_compressed_tile_payloads_are_copied_exactly(self):
        first = gzip.compress(sample(10).SerializeToString())
        second = gzip.compress(sample(20).SerializeToString())
        stream = io.BytesIO()
        writer = ExactWriter(stream)
        writer.write_tile(zxy_to_tileid(1, 0, 0), first)
        writer.write_tile(zxy_to_tileid(1, 1, 1), second)
        header = {'tile_type': TileType.MVT, 'tile_compression': Compression.GZIP,
                  'min_lon_e7': -1800000000, 'max_lon_e7': 1800000000,
                  'min_lat_e7': -850511287, 'max_lat_e7': 850511287,
                  'center_lon_e7': 0, 'center_lat_e7': 0, 'center_zoom': 1}
        writer.finalize(header, {'vector_layers': [{'id': 'roads'}]})
        data = stream.getvalue()
        reader = Reader(lambda offset, length: data[offset:offset + length])
        self.assertEqual(reader.get(1, 0, 0), first)
        self.assertEqual(reader.get(1, 1, 1), second)
        self.assertEqual(reader.header()['addressed_tiles_count'], 2)
        self.assertEqual(reader.header()['tile_contents_count'], 2)


if __name__ == '__main__':
    unittest.main()
