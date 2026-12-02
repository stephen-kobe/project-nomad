import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import install_detailed_maps as installer
from index_detailed_terrain import terrain_index


class Response(io.BytesIO):
    status = 206

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class MapInstallationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name)
        self.stage, self.target = base / 'stage', base / 'live'
        self.stage.mkdir()
        self.target.mkdir()
        (self.target / 'topo.js').write_text('previous topography')
        (self.target / 'dem/0/0').mkdir(parents=True)
        (self.target / 'dem/0/0/0.webp').write_bytes(b'old terrain')
        for zoom in [13, 14]:
            directory = self.stage / f'dem/{zoom}/100'
            directory.mkdir(parents=True)
            (directory / '200.webp').write_bytes(b'new terrain')
        self.archive = b'PMTiles' + bytes(120)
        (self.stage / 'france-detail.pmtiles').write_bytes(self.archive)
        (self.stage / 'france-detail.pmtiles.json').write_text(json.dumps({
            'bbox': None, 'features': installer.EXPECTED, 'size_bytes': len(self.archive),
            'sha256': hashlib.sha256(self.archive).hexdigest(),
        }))
        (self.stage / 'terrain-ready.json').write_text(json.dumps([{'tiles': 2, 'bytes': 22}]))
        self.profile = {'vector_url': '/france-topo/detail/france-detail.bin'}
        (self.stage / 'detail-profile.json').write_text(json.dumps(self.profile))
        installer.prepare(self.stage, self.target)
        self.profile = json.loads((self.stage / 'detail-profile.json').read_text())
        self.status = base / 'status.json'

    def remote(self, request, timeout):
        if isinstance(request, str):
            return Response(json.dumps(self.profile).encode())
        self.assertEqual(request.get_header('Range'), 'bytes=0-126')
        return Response(self.archive)

    def run_install(self):
        with patch('install_detailed_maps.os.geteuid', return_value=0):
            installer.install(self.stage, self.target, self.status)

    def test_installs_separate_vector_archive_and_exact_terrain(self):
        with patch('urllib.request.urlopen', side_effect=self.remote):
            self.run_install()
        self.assertEqual(json.loads(self.status.read_text())['state'], 'complete')
        self.assertEqual((self.target / 'detail/france-detail.bin').read_bytes(), self.archive)
        self.assertEqual((self.target / 'dem/14/100/200.webp').read_bytes(), b'new terrain')
        self.assertFalse((self.stage / 'france-detail.pmtiles').exists())
        self.assertEqual(terrain_index([self.target / 'dem'])[1], 3)

    def test_failed_http_check_restores_programs_and_returns_data_to_staging(self):
        with patch('urllib.request.urlopen', side_effect=OSError('unavailable')):
            with self.assertRaisesRegex(OSError, 'unavailable'):
                self.run_install()
        self.assertEqual((self.target / 'topo.js').read_text(), 'previous topography')
        self.assertFalse((self.target / 'detail-profile.json').exists())
        self.assertFalse((self.target / 'dem/14').exists())
        self.assertTrue((self.stage / 'dem/14/100/200.webp').exists())
        self.assertEqual((self.stage / 'france-detail.pmtiles').read_bytes(), self.archive)
        state = json.loads(self.status.read_text())
        self.assertEqual(state['state'], 'failed')
        self.assertEqual(state['rollback_errors'], [])

    def test_running_installation_again_recognizes_the_installed_data(self):
        with patch('urllib.request.urlopen', side_effect=self.remote):
            self.run_install()
        with patch('urllib.request.urlopen', side_effect=AssertionError('No new installation needed')):
            self.run_install()
        self.assertTrue(json.loads(self.status.read_text())['already_installed'])
        self.assertFalse((self.stage / 'france-detail.pmtiles').exists())
        self.assertEqual((self.target / 'detail/france-detail.bin').read_bytes(), self.archive)

    def test_modified_tile_is_rejected_before_any_live_change(self):
        (self.stage / 'dem/14/100/200.webp').write_bytes(b'bad terrain')
        with self.assertRaisesRegex(ValueError, 'Tuile différente'):
            self.run_install()
        self.assertEqual((self.target / 'topo.js').read_text(), 'previous topography')
        self.assertFalse((self.target / 'detail-profile.json').exists())
        self.assertTrue((self.stage / 'france-detail.pmtiles').exists())


class TerrainIndexTests(unittest.TestCase):
    def test_intervals_use_flat_pairs_expected_by_browser_and_preserve_holes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            column = root / '14/100'
            column.mkdir(parents=True)
            for y in [4, 5, 6, 9, 10, 20]:
                (column / f'{y}.webp').write_bytes(b'x')
            result, count, size = terrain_index([root])
            self.assertEqual(result, {'14/100': [4, 6, 9, 10, 20, 20]})
            self.assertEqual((count, size), (6, 6))


class AtomicStatusTests(unittest.TestCase):
    def test_existing_temporary_symlink_cannot_redirect_a_status_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            victim = root / 'unrelated-file'
            victim.write_text('preserve this file')
            status = root / 'status.json'
            status.with_name('status.json.part').symlink_to(victim)
            installer.atomic_json(status, {'state': 'checking'})
            self.assertEqual(victim.read_text(), 'preserve this file')
            self.assertEqual(json.loads(status.read_text()), {'state': 'checking'})


if __name__ == '__main__':
    unittest.main()
